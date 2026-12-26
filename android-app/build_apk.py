"""Build and sign the El-Kabir Estate Android APK using the local JDK & Android SDK."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

from PIL import Image


ROOT_DIR = Path(__file__).resolve().parent.parent
ANDROID_DIR = Path(__file__).resolve().parent
BUILD_DIR = ANDROID_DIR / 'build'
OUTPUT_DIR = ROOT_DIR / 'portal' / 'mobile_builds'
OUTPUT_APK = OUTPUT_DIR / 'el-kabir-estate.apk'
OUTPUT_META = OUTPUT_DIR / 'apk_metadata.json'
KEYSTORE_PATH = ANDROID_DIR / 'elkabir-release.keystore'

APP_ID = 'com.elkabirestate.portal'
VERSION_CODE = 4
VERSION_NAME = '1.0.3'
DEFAULT_PRODUCTION_URL = 'https://elkabeer.vercel.app'


def _find_tool(binary_name: str, candidates: list[Path]) -> Path:
    found = shutil.which(binary_name)
    if found:
        return Path(found)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f'Required tool not found: {binary_name}')


def _locate_sdk_and_jdk() -> dict[str, Path]:
    jdk_home = Path(os.getenv('JAVA_HOME') or r'C:\Users\USER\AppData\Local\Programs\jdk21')
    sdk_home = Path(
        os.getenv('ANDROID_HOME')
        or os.getenv('ANDROID_SDK_ROOT')
        or r'C:\Users\USER\AppData\Local\Android\Sdk'
    )

    build_tools_root = sdk_home / 'build-tools'
    build_tool_dirs = sorted(
        [d for d in build_tools_root.iterdir() if d.is_dir()],
        reverse=True,
    ) if build_tools_root.is_dir() else []
    if not build_tool_dirs:
        raise FileNotFoundError(f'No Android build-tools found under {build_tools_root}')
    bt = build_tool_dirs[0]

    platforms_root = sdk_home / 'platforms'
    platform_dirs = sorted(
        [d for d in platforms_root.iterdir() if d.is_dir() and (d / 'android.jar').is_file()],
        reverse=True,
    ) if platforms_root.is_dir() else []
    if not platform_dirs:
        raise FileNotFoundError(f'No Android platform android.jar found under {platforms_root}')

    return {
        'jdk_home': jdk_home,
        'javac': _find_tool('javac', [jdk_home / 'bin' / 'javac.exe']),
        'keytool': _find_tool('keytool', [jdk_home / 'bin' / 'keytool.exe']),
        'android_jar': platform_dirs[0] / 'android.jar',
        'aapt2': _find_tool('aapt2', [bt / 'aapt2.exe']),
        'd8': _find_tool('d8', [bt / 'd8.bat', bt / 'd8']),
        'zipalign': _find_tool('zipalign', [bt / 'zipalign.exe']),
        'apksigner': _find_tool('apksigner', [bt / 'apksigner.bat', bt / 'apksigner']),
    }


def _run(cmd: list[str], env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f'Command failed ({proc.returncode}): {" ".join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'
        )
    return proc.stdout


def _generate_mipmap_icons(res_dir: Path) -> None:
    src_icon = ROOT_DIR / 'static' / 'icons' / 'icon-512.png'
    if not src_icon.is_file():
        src_icon = ROOT_DIR / 'static' / 'icons' / 'icon-192.png'
    if not src_icon.is_file():
        raise FileNotFoundError('Missing source estate icon in static/icons/')

    densities = {
        'mipmap-mdpi': 48,
        'mipmap-hdpi': 72,
        'mipmap-xhdpi': 96,
        'mipmap-xxhdpi': 144,
        'mipmap-xxxhdpi': 192,
    }
    base_img = Image.open(src_icon).convert('RGBA')
    for folder, size in densities.items():
        target_dir = res_dir / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        resized = base_img.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(target_dir / 'ic_launcher.png', format='PNG')
        resized.save(target_dir / 'ic_launcher_round.png', format='PNG')


def _ensure_keystore(tools: dict[str, Path], env: dict[str, str]) -> None:
    if KEYSTORE_PATH.is_file():
        return
    _run(
        [
            str(tools['keytool']),
            '-genkeypair',
            '-v',
            '-keystore',
            str(KEYSTORE_PATH),
            '-alias',
            'elkabir',
            '-keyalg',
            'RSA',
            '-keysize',
            '2048',
            '-validity',
            '10000',
            '-storepass',
            'ElKabirEstate2026!',
            '-keypass',
            'ElKabirEstate2026!',
            '-dname',
            'CN=El-Kabir Police Housing Estate, OU=Secretariat, O=El-Kabir Estate, L=Keffi, ST=Nasarawa, C=NG',
        ],
        env=env,
    )


def build_apk(server_url: str = '') -> Path:
    tools = _locate_sdk_and_jdk()
    env = os.environ.copy()
    env['JAVA_HOME'] = str(tools['jdk_home'])

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    gen_dir = BUILD_DIR / 'gen'
    res_flat_dir = BUILD_DIR / 'res_flat'
    classes_dir = BUILD_DIR / 'classes'
    dex_dir = BUILD_DIR / 'dex'
    res_copy_dir = BUILD_DIR / 'res'
    for d in (gen_dir, res_flat_dir, classes_dir, dex_dir):
        d.mkdir(parents=True, exist_ok=True)

    shutil.copytree(ANDROID_DIR / 'src' / 'main' / 'res', res_copy_dir)
    _generate_mipmap_icons(res_copy_dir)
    _ensure_keystore(tools, env)

    compiled_zip = BUILD_DIR / 'compiled_res.zip'
    _run(
        [
            str(tools['aapt2']),
            'compile',
            '--dir',
            str(res_copy_dir),
            '-o',
            str(compiled_zip),
        ],
        env=env,
    )

    manifest_src = (ANDROID_DIR / 'AndroidManifest.xml').read_text(encoding='utf-8')
    manifest_patched = re.sub(
        r'android:versionCode="\d+"',
        f'android:versionCode="{VERSION_CODE}"',
        manifest_src,
    )
    manifest_patched = re.sub(
        r'android:versionName="[^"]+"',
        f'android:versionName="{VERSION_NAME}"',
        manifest_patched,
    )
    build_manifest = BUILD_DIR / 'AndroidManifest.xml'
    build_manifest.write_text(manifest_patched, encoding='utf-8')

    unaligned_apk = BUILD_DIR / 'app-unaligned.apk'
    _run(
        [
            str(tools['aapt2']),
            'link',
            '-I',
            str(tools['android_jar']),
            '--manifest',
            str(build_manifest),
            '--java',
            str(gen_dir),
            '-A',
            str(ANDROID_DIR / 'src' / 'main' / 'assets'),
            '--min-sdk-version',
            '24',
            '--target-sdk-version',
            '36',
            '--version-code',
            str(VERSION_CODE),
            '--version-name',
            VERSION_NAME,
            '-o',
            str(unaligned_apk),
            str(compiled_zip),
        ],
        env=env,
    )

    build_config_dir = gen_dir / 'com' / 'elkabirestate' / 'portal'
    build_config_dir.mkdir(parents=True, exist_ok=True)
    escaped_url = server_url.strip().rstrip('/').replace('\\', '\\\\').replace('"', '\\"')
    (build_config_dir / 'BuildConfig.java').write_text(
        f"""package {APP_ID};

public final class BuildConfig {{
    public static final String APPLICATION_ID = "{APP_ID}";
    public static final int VERSION_CODE = {VERSION_CODE};
    public static final String VERSION_NAME = "{VERSION_NAME}";
    public static final String DEFAULT_SERVER_URL = "{escaped_url}";
}}
""",
        encoding='utf-8',
    )

    java_sources = [str(p) for p in (ANDROID_DIR / 'src' / 'main' / 'java').rglob('*.java')]
    java_sources.extend(str(p) for p in gen_dir.rglob('*.java'))
    _run(
        [
            str(tools['javac']),
            '-source',
            '11',
            '-target',
            '11',
            '-classpath',
            str(tools['android_jar']),
            '-d',
            str(classes_dir),
            *java_sources,
        ],
        env=env,
    )

    class_files = [str(p) for p in classes_dir.rglob('*.class')]
    _run(
        [
            str(tools['d8']),
            '--min-api',
            '24',
            '--lib',
            str(tools['android_jar']),
            '--output',
            str(dex_dir),
            *class_files,
        ],
        env=env,
    )

    with zipfile.ZipFile(unaligned_apk, 'a', compression=zipfile.ZIP_DEFLATED) as apk_zip:
        for dex_file in sorted(dex_dir.glob('*.dex')):
            apk_zip.write(dex_file, dex_file.name)

    aligned_apk = BUILD_DIR / 'app-aligned.apk'
    _run(
        [
            str(tools['zipalign']),
            '-f',
            '-p',
            '4',
            str(unaligned_apk),
            str(aligned_apk),
        ],
        env=env,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _run(
        [
            str(tools['apksigner']),
            'sign',
            '--ks',
            str(KEYSTORE_PATH),
            '--ks-key-alias',
            'elkabir',
            '--ks-pass',
            'pass:ElKabirEstate2026!',
            '--key-pass',
            'pass:ElKabirEstate2026!',
            '--out',
            str(OUTPUT_APK),
            str(aligned_apk),
        ],
        env=env,
    )

    verify_out = _run(
        [str(tools['apksigner']), 'verify', '--verbose', str(OUTPUT_APK)],
        env=env,
    )

    meta = {
        'package_id': APP_ID,
        'version_name': VERSION_NAME,
        'version_code': VERSION_CODE,
        'default_server_url': server_url.strip().rstrip('/'),
        'size_bytes': OUTPUT_APK.stat().st_size,
        'built_at': datetime.now(timezone.utc).isoformat(),
    }
    OUTPUT_META.write_text(json.dumps(meta, indent=2), encoding='utf-8')
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    print(f'Built signed APK: {OUTPUT_APK} ({meta["size_bytes"]} bytes)')
    print(verify_out.strip())
    return OUTPUT_APK


def main() -> int:
    parser = argparse.ArgumentParser(description='Build signed El-Kabir Estate Android APK.')
    parser.add_argument(
        '--server-url',
        default=os.getenv('MOBILE_APP_SERVER_URL', DEFAULT_PRODUCTION_URL) or DEFAULT_PRODUCTION_URL,
        help='Default portal base URL baked into BuildConfig.DEFAULT_SERVER_URL.',
    )
    args = parser.parse_args()
    build_apk(server_url=args.server_url)
    return 0


if __name__ == '__main__':
    sys.exit(main())
