(function () {
    const root = document.getElementById('mobileAppRoot');
    if (!root) return;

    const endpoints = {
        session: root.dataset.sessionUrl,
        login: root.dataset.loginUrl,
        logout: root.dataset.logoutUrl,
        dashboard: root.dataset.dashboardUrl,
        notices: root.dataset.noticesUrl,
        profile: root.dataset.profileUrl,
        apkDownload: root.dataset.apkDownloadUrl,
        iosProfile: root.dataset.iosProfileUrl,
        webPortal: root.dataset.webPortalUrl,
        webRegister: root.dataset.webRegisterUrl,
    };

    const state = {
        user: null,
        apkDownload: null,
        iosProfile: null,
        tab: 'home',
        noticeCategory: 'all',
        noticeQuery: '',
        dashboard: null,
        noticesData: null,
        profileMeta: null,
        deferredInstallPrompt: null,
    };

    const els = {
        content: document.getElementById('mMainContent'),
        tabbar: document.getElementById('mTabbar'),
        subTitle: document.getElementById('mHeaderSub'),
        refreshBtn: document.getElementById('mRefreshBtn'),
        installBtn: document.getElementById('mInstallBtn'),
        sheetBackdrop: document.getElementById('mSheetBackdrop'),
        sheetBody: document.getElementById('mSheetBody'),
        toast: document.getElementById('mToast'),
    };

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content && meta.content !== 'NOTPROVIDED') return meta.content;
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : '';
    }

    function escapeHtml(val) {
        return String(val ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function showToast(msg) {
        if (!els.toast) return;
        els.toast.textContent = msg;
        els.toast.classList.add('show');
        clearTimeout(showToast._t);
        showToast._t = setTimeout(() => els.toast.classList.remove('show'), 2800);
    }

    function openSheet(html) {
        els.sheetBody.innerHTML = html;
        els.sheetBackdrop.classList.add('open');
    }

    function closeSheet() {
        els.sheetBackdrop.classList.remove('open');
    }

    if (els.sheetBackdrop) {
        els.sheetBackdrop.addEventListener('click', (e) => {
            if (e.target === els.sheetBackdrop) closeSheet();
        });
    }

    async function apiFetch(url, options = {}) {
        const opts = {
            credentials: 'same-origin',
            headers: { ...(options.headers || {}) },
            ...options,
        };
        if (opts.method && opts.method.toUpperCase() !== 'GET') {
            opts.headers['X-CSRFToken'] = getCsrfToken();
        }
        const resp = await fetch(url, opts);
        let data = {};
        try {
            data = await resp.json();
        } catch (err) {
            data = { ok: false, error: 'Unexpected server response.' };
        }
        return { status: resp.status, ok: resp.ok && data.ok !== false, data };
    }

    function renderAvatar(user, extraClass = '') {
        if (user && user.profile_photo_url) {
            return `<span class="m-avatar ${extraClass}"><img src="${escapeHtml(user.profile_photo_url)}" alt="${escapeHtml(user.full_name)}"></span>`;
        }
        const initials = user && user.initials ? user.initials : 'E';
        return `<span class="m-avatar ${extraClass}">${escapeHtml(initials)}</span>`;
    }

    function statusBadgeClass(status) {
        if (status === 'active' || status === 'approved') return 'm-badge-green';
        if (status === 'pending' || status === 'needs_correction') return 'm-badge-amber';
        if (status === 'revoked' || status === 'expired' || status === 'rejected') return 'm-badge-red';
        return 'm-badge-neutral';
    }

    function syncTabBar() {
        const authed = Boolean(state.user);
        els.tabbar.classList.toggle('m-hidden', !authed);
        document.querySelectorAll('.m-tab').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.tab === state.tab);
        });
    }

    function renderLogin(errorMsg = '') {
        els.tabbar.classList.add('m-hidden');
        els.subTitle.textContent = 'Sign in to continue';
        els.content.innerHTML = `
            <div class="m-hero-card">
                <div style="font-size:12px;opacity:.85;text-transform:uppercase;letter-spacing:.08em;font-weight:600;">El-Kabir Police Housing Estate</div>
                <h1 style="margin:6px 0 4px;font-size:22px;font-weight:700;">Resident Mobile App</h1>
                <p style="margin:0;font-size:13.5px;opacity:.9;">Read estate notices, track dues, follow committees, and manage your residence profile on iPhone &amp; Android.</p>
            </div>
            <div class="m-card">
                <h2 style="margin:0 0 12px;font-size:17px;">Sign In</h2>
                ${errorMsg ? `<div class="m-alert m-alert-danger">${escapeHtml(errorMsg)}</div>` : ''}
                <form id="mLoginForm" method="post" action="${escapeHtml(endpoints.webPortal)}accounts/login/">
                    <div class="m-field">
                        <label class="m-label" for="mIdentifier">Phone Number or Email</label>
                        <input class="m-input" id="mIdentifier" name="username" autocomplete="username" placeholder="e.g. 08030000020" required>
                    </div>
                    <div class="m-field">
                        <label class="m-label" for="mPassword">Password</label>
                        <input class="m-input" id="mPassword" name="password" type="password" autocomplete="current-password" placeholder="Enter your password" required>
                    </div>
                    <label style="display:flex;align-items:center;gap:8px;font-size:13.5px;margin-bottom:14px;">
                        <input type="checkbox" id="mRememberMe" checked> Save my login (keep me signed in)
                    </label>
                    <button type="submit" class="m-btn m-btn-primary" id="mLoginSubmit">Sign In</button>
                </form>
                <div style="display:flex;justify-content:space-between;gap:8px;margin-top:14px;font-size:13px;">
                    <a href="${escapeHtml(endpoints.webRegister)}" style="color:var(--m-green);font-weight:600;text-decoration:none;">Register new resident</a>
                    <a href="${escapeHtml(endpoints.webPortal)}" style="color:var(--m-muted);text-decoration:none;">Open full web portal</a>
                </div>
            </div>
        `;
        document.getElementById('mLoginForm').addEventListener('submit', async (e) => {
            e.preventDefault();
            const btn = document.getElementById('mLoginSubmit');
            const identifierVal = document.getElementById('mIdentifier').value.trim();
            const passwordVal = document.getElementById('mPassword').value;
            const rememberVal = document.getElementById('mRememberMe').checked;
            btn.disabled = true;
            btn.textContent = 'Signing in...';
            const res = await apiFetch(endpoints.login, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    identifier: identifierVal,
                    password: passwordVal,
                    remember_me: rememberVal,
                }),
            });
            if (!res.ok) {
                renderLogin(res.data.error || 'Sign in failed.');
                return;
            }
            if (rememberVal && window.PasswordCredential && navigator.credentials && typeof navigator.credentials.store === 'function') {
                try {
                    const cred = new window.PasswordCredential({
                        id: identifierVal,
                        password: passwordVal,
                        name: res.data.user && res.data.user.full_name ? res.data.user.full_name : identifierVal,
                    });
                    navigator.credentials.store(cred).catch(() => {});
                } catch (err) { }
            }
            if (window.ElKabirAndroid && typeof window.ElKabirAndroid.persistSession === 'function') {
                try {
                    window.ElKabirAndroid.persistSession();
                } catch (err) { }
            }
            state.user = res.data.user;
            state.apkDownload = res.data.apk_download || state.apkDownload;
            state.iosProfile = res.data.ios_profile || state.iosProfile;
            state.tab = state.user.is_approved_member ? 'home' : 'profile';
            showToast(`Welcome, ${state.user.full_name}`);
            await loadActiveTab();
        });
    }

    function isRunningInsideApk() {
        return Boolean(window.ElKabirAndroid && typeof window.ElKabirAndroid.getAppVersion === 'function');
    }

    function openIosInstallSheet() {
        const iosProfileHref = (state.iosProfile && state.iosProfile.download_url) || endpoints.iosProfile;
        const canDownloadProfile = Boolean(state.user && iosProfileHref);
        openSheet(`
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <h2 style="margin:0;font-size:17px;">Install on iPhone / iPad (iOS)</h2>
                <button type="button" class="m-icon-btn" id="mCloseInstallSheet">Close</button>
            </div>
            <p style="margin:0 0 10px;font-size:13.5px;color:var(--m-muted);line-height:1.45;">
                Apple iOS does not allow direct website <code>.ipa</code> sideloading without the App Store, so install the full-screen <strong>El-Kabir Estate</strong> app icon using either option below:
            </p>
            <div style="padding:11px 12px;border-radius:12px;background:var(--m-surface);border:1px solid var(--m-border);margin-bottom:12px;">
                <div style="font-weight:700;font-size:13.5px;margin-bottom:6px;">Option 1 · Instant Safari Home Screen App</div>
                <ol style="margin:0;padding-left:18px;font-size:13px;line-height:1.6;">
                    <li>Open this page in <strong>Safari</strong> on your iPhone.</li>
                    <li>Tap the <strong>Share</strong> icon (square with upward arrow).</li>
                    <li>Tap <strong>Add to Home Screen</strong>, then <strong>Add</strong>.</li>
                </ol>
            </div>
            ${canDownloadProfile ? `
                <div style="padding:11px 12px;border-radius:12px;background:var(--m-green-soft);border:1px solid rgba(20,77,50,0.22);margin-bottom:14px;">
                    <div style="font-weight:700;font-size:13.5px;color:var(--m-green-dark);margin-bottom:4px;">Option 2 · Download iPhone Profile (.mobileconfig)</div>
                    <p style="margin:0 0 8px;font-size:12.5px;color:var(--m-ink);line-height:1.45;">
                        Downloads an Apple Home Screen Web Clip pointing directly to this portal. After downloading in Safari, open <strong>Settings → Profile Downloaded → Install</strong>.
                    </p>
                    <a href="${escapeHtml(iosProfileHref)}" download="el-kabir-estate-iphone.mobileconfig" class="m-btn m-btn-primary">Download iPhone Profile</a>
                </div>
            ` : ''}
            <button type="button" class="m-btn m-btn-secondary" id="mInstallGotIt">Close</button>
        `);
        document.getElementById('mCloseInstallSheet').addEventListener('click', closeSheet);
        document.getElementById('mInstallGotIt').addEventListener('click', closeSheet);
    }

    function renderApkDownloadCard(compact = false) {
        if (!state.user) return '';
        if (isRunningInsideApk()) {
            const apkVer = window.ElKabirAndroid.getAppVersion();
            const activeServer = window.ElKabirAndroid.getServerUrl ? window.ElKabirAndroid.getServerUrl() : '';
            if (compact) return '';
            return `
                <div class="m-apk-card">
                    <div class="m-apk-head">
                        <h3 class="m-apk-title">Android App Installed</h3>
                        <span class="m-badge m-badge-green">v${escapeHtml(apkVer)}</span>
                    </div>
                    <p style="margin:0 0 10px;font-size:13px;color:var(--m-muted);">
                        You are running the El-Kabir Estate Android APK.${activeServer ? ` Connected to <span class="mono">${escapeHtml(activeServer)}</span>.` : ''}
                    </p>
                    <button type="button" class="m-btn m-btn-secondary" data-change-apk-server>Change Estate Server URL</button>
                </div>
            `;
        }
        if (isIosBrowser() && isStandalone()) {
            if (compact) return '';
            return `
                <div class="m-apk-card">
                    <div class="m-apk-head">
                        <h3 class="m-apk-title">iPhone App Installed</h3>
                        <span class="m-badge m-badge-green">iOS Full-Screen</span>
                    </div>
                    <p style="margin:0;font-size:13px;color:var(--m-muted);">
                        You are running the installed El-Kabir Estate iOS Home Screen app.
                    </p>
                </div>
            `;
        }

        const apk = state.apkDownload;
        const ios = state.iosProfile;
        const hasApk = Boolean(apk && apk.available);
        const hasIos = Boolean(ios && ios.available);
        if (!hasApk && !hasIos) return '';

        const downloadHref = (apk && apk.download_url) || endpoints.apkDownload;
        const iosHref = (ios && ios.download_url) || endpoints.iosProfile;
        const onIos = isIosBrowser();

        return `
            <div class="m-apk-card" id="mApkDownloadCard">
                <div class="m-apk-head">
                    <h3 class="m-apk-title">${onIos ? 'Install on iPhone (iOS)' : 'Mobile App Downloads'}</h3>
                    ${hasApk ? `<span class="m-badge m-badge-green">v${escapeHtml(apk.version)} · ${escapeHtml(apk.size_label)}</span>` : '<span class="m-badge m-badge-green">iOS &amp; Android</span>'}
                </div>
                <p style="margin:0 0 10px;font-size:13px;color:var(--m-muted);line-height:1.45;">
                    ${onIos
                ? 'Install El-Kabir Estate onto your iPhone Home Screen in full-screen mode via Safari or our Apple Web Clip profile.'
                : 'Get the standalone Android APK package or install directly onto an iPhone Home Screen from your logged-in account.'}
                </p>
                ${!onIos && apk && apk.server_origin ? `
                    <div class="m-apk-server-box">
                        <div style="min-width:0;">
                            <div style="font-size:11px;color:var(--m-muted);font-weight:600;">Portal URL for Android APK setup</div>
                            <code>${escapeHtml(apk.server_origin)}</code>
                        </div>
                        <button type="button" class="m-btn m-btn-secondary m-btn-sm" data-copy-apk-origin="${escapeHtml(apk.server_origin)}">Copy</button>
                    </div>
                ` : ''}
                <div style="display:grid;gap:8px;margin-top:8px;">
                    ${onIos && hasIos ? `<a href="${escapeHtml(iosHref)}" download="el-kabir-estate-iphone.mobileconfig" class="m-btn m-btn-primary">Download iPhone Profile (.mobileconfig)</a>` : ''}
                    ${onIos ? `<button type="button" class="m-btn m-btn-secondary" data-open-ios-guide>iPhone Safari Install Steps</button>` : ''}
                    ${hasApk ? `<a href="${escapeHtml(downloadHref)}" download="${escapeHtml(apk.filename || 'el-kabir-estate.apk')}" class="m-btn ${onIos ? 'm-btn-secondary' : 'm-btn-primary'}">Download Android APK (${escapeHtml(apk.size_label)})</a>` : ''}
                    ${!onIos && hasIos ? `<button type="button" class="m-btn m-btn-secondary" data-open-ios-guide>iPhone / iPad Install (.mobileconfig &amp; Safari)</button>` : ''}
                </div>
            </div>
        `;
    }

    function bindApkCardActions() {
        els.content.querySelectorAll('[data-copy-apk-origin]').forEach((btn) => {
            btn.addEventListener('click', async () => {
                const url = btn.dataset.copyApkOrigin;
                try {
                    await navigator.clipboard.writeText(url);
                    showToast('Portal URL copied');
                } catch (e) {
                    showToast(url);
                }
            });
        });
        els.content.querySelectorAll('[data-change-apk-server]').forEach((btn) => {
            btn.addEventListener('click', () => {
                if (window.ElKabirAndroid && window.ElKabirAndroid.openServerSetup) {
                    window.ElKabirAndroid.openServerSetup();
                }
            });
        });
        els.content.querySelectorAll('[data-open-ios-guide]').forEach((btn) => {
            btn.addEventListener('click', openIosInstallSheet);
        });
    }

    function renderPendingNotice() {
        const u = state.user;
        els.content.innerHTML = `
            <div class="m-card">
                <span class="m-badge m-badge-amber">${escapeHtml(u.approval_label)}</span>
                <h2 style="margin:10px 0 6px;font-size:18px;">Awaiting Estate Verification</h2>
                <p style="margin:0 0 12px;color:var(--m-muted);font-size:13.5px;">
                    Your account for <strong>${escapeHtml(u.residence_label)}</strong> is being reviewed by an Estate Administrator. Gate codes and estate notices unlock once approved.
                </p>
                ${u.rejection_reason ? `<div class="m-alert m-alert-danger"><strong>Note:</strong> ${escapeHtml(u.rejection_reason)}</div>` : ''}
                <div style="display:grid;gap:8px;">
                    <button type="button" class="m-btn m-btn-primary" id="mCheckApprovalBtn">Check Approval Status</button>
                    <button type="button" class="m-btn m-btn-secondary" id="mGoProfileBtn">Update Residence &amp; Photo</button>
                    <button type="button" class="m-btn m-btn-danger" id="mPendingLogoutBtn">Sign Out</button>
                </div>
            </div>
            ${renderApkDownloadCard(false)}
        `;
        document.getElementById('mCheckApprovalBtn').addEventListener('click', () => bootstrap(true));
        document.getElementById('mGoProfileBtn').addEventListener('click', () => switchTab('profile'));
        document.getElementById('mPendingLogoutBtn').addEventListener('click', handleLogout);
        bindApkCardActions();
    }

    function showNoticeSheet(notice) {
        openSheet(`
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <span class="m-badge m-badge-green">${escapeHtml(notice.category_label)}</span>
                <button type="button" class="m-icon-btn" id="mCloseNoticeSheet">Close</button>
            </div>
            <h2 style="margin:0 0 6px;font-size:18px;">${escapeHtml(notice.title)}</h2>
            <div style="font-size:12.5px;color:var(--m-muted);margin-bottom:12px;">
                ${escapeHtml(notice.created_at)} · ${escapeHtml(notice.author_name)}
            </div>
            ${notice.event_date || notice.event_location ? `
                <div class="m-alert m-alert-info" style="margin-bottom:12px;">
                    ${notice.event_date ? `<div><strong>Date:</strong> ${escapeHtml(notice.event_date)}</div>` : ''}
                    ${notice.event_location ? `<div><strong>Venue:</strong> ${escapeHtml(notice.event_location)}</div>` : ''}
                </div>` : ''}
            <div style="font-size:14.5px;line-height:1.6;white-space:pre-line;color:var(--m-ink);">${escapeHtml(notice.body)}</div>
            ${notice.attachment_url ? `<a href="${escapeHtml(notice.attachment_url)}" target="_blank" rel="noopener" class="m-btn m-btn-secondary" style="margin-top:14px;">Open Attachment</a>` : ''}
        `);
        document.getElementById('mCloseNoticeSheet').addEventListener('click', closeSheet);
    }

    function renderHomeSkeleton() {
        return `
            <div class="m-hero-card is-skeleton" aria-hidden="true">
                <div class="m-skeleton-between" style="margin-bottom: 12px;">
                    <span class="m-skeleton-line w-35"></span>
                    <span class="m-skeleton-pill"></span>
                </div>
                <div class="m-skeleton-row">
                    <span class="m-skeleton-avatar"></span>
                    <div class="m-skeleton-stack-sm" style="flex: 1;">
                        <span class="m-skeleton-line is-title w-65"></span>
                        <span class="m-skeleton-line w-45"></span>
                    </div>
                </div>
            </div>
            <div class="m-kpi-grid" aria-hidden="true">
                <div class="m-kpi m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-55"></span>
                    <span class="m-skeleton-line is-title w-35"></span>
                </div>
                <div class="m-kpi m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-65"></span>
                    <span class="m-skeleton-line is-title w-45"></span>
                </div>
                <div class="m-kpi m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-55"></span>
                    <span class="m-skeleton-line is-title w-45"></span>
                </div>
                <div class="m-kpi m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-65"></span>
                    <span class="m-skeleton-line is-title w-35"></span>
                </div>
            </div>
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <span class="m-skeleton-line is-subtitle w-45"></span>
                <div class="m-item m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-75"></span>
                    <span class="m-skeleton-line w-95"></span>
                </div>
                <div class="m-item m-skeleton-stack-sm">
                    <span class="m-skeleton-line w-65"></span>
                    <span class="m-skeleton-line w-85"></span>
                </div>
            </div>
        `;
    }

    function renderNoticesSkeleton() {
        return `
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <span class="m-skeleton-line is-subtitle w-45"></span>
                <span class="m-skeleton-input"></span>
                <div class="m-skeleton-pills">
                    <span class="m-skeleton-pill"></span>
                    <span class="m-skeleton-pill"></span>
                    <span class="m-skeleton-pill"></span>
                </div>
            </div>
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <div class="m-item m-skeleton-stack-sm">
                    <div class="m-skeleton-between">
                        <span class="m-skeleton-line is-subtitle w-55"></span>
                        <span class="m-skeleton-pill is-sm"></span>
                    </div>
                    <span class="m-skeleton-line w-95"></span>
                    <span class="m-skeleton-line w-75"></span>
                </div>
                <div class="m-item m-skeleton-stack-sm">
                    <div class="m-skeleton-between">
                        <span class="m-skeleton-line is-subtitle w-45"></span>
                        <span class="m-skeleton-pill is-sm"></span>
                    </div>
                    <span class="m-skeleton-line w-85"></span>
                    <span class="m-skeleton-line w-65"></span>
                </div>
                <div class="m-item m-skeleton-stack-sm">
                    <div class="m-skeleton-between">
                        <span class="m-skeleton-line is-subtitle w-55"></span>
                        <span class="m-skeleton-pill is-sm"></span>
                    </div>
                    <span class="m-skeleton-line w-95"></span>
                </div>
            </div>
        `;
    }

    function renderProfileSkeleton() {
        return `
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <div class="m-skeleton-row">
                    <span class="m-skeleton-avatar"></span>
                    <div class="m-skeleton-stack-sm" style="flex: 1;">
                        <span class="m-skeleton-line is-title w-55"></span>
                        <span class="m-skeleton-line w-75"></span>
                    </div>
                </div>
                <div class="m-skeleton-pills">
                    <span class="m-skeleton-pill"></span>
                    <span class="m-skeleton-pill"></span>
                </div>
            </div>
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <span class="m-skeleton-line is-subtitle w-45"></span>
                <span class="m-skeleton-input"></span>
                <span class="m-skeleton-input"></span>
                <span class="m-skeleton-input"></span>
                <span class="m-skeleton-btn"></span>
            </div>
            <div class="m-card m-skeleton-stack" aria-hidden="true">
                <span class="m-skeleton-line is-subtitle w-35"></span>
                <span class="m-skeleton-line w-85"></span>
                <span class="m-skeleton-btn"></span>
            </div>
        `;
    }

    async function renderHomeTab() {
        els.subTitle.textContent = state.user.residence_label;
        els.content.setAttribute('aria-busy', 'true');
        els.content.innerHTML = renderHomeSkeleton();
        const res = await apiFetch(endpoints.dashboard);
        els.content.removeAttribute('aria-busy');
        if (res.status === 401) return renderLogin();
        if (res.status === 403 && res.data.code === 'pending_approval') {
            state.user = res.data.user || state.user;
            return renderPendingNotice();
        }
        if (!res.ok) {
            els.content.innerHTML = `<div class="m-alert m-alert-danger">${escapeHtml(res.data.error || 'Unable to load dashboard.')}</div>`;
            return;
        }
        state.dashboard = res.data;
        state.user = res.data.user;
        const { stats, latest_notices } = res.data;

        els.content.innerHTML = `
            <div class="m-hero-card">
                <div class="m-hero-row">
                    ${renderAvatar(state.user)}
                    <div style="min-width:0;flex:1;">
                        <div style="font-size:12px;opacity:.85;">${escapeHtml(state.user.role_summary)}</div>
                        <div style="font-size:18px;font-weight:700;line-height:1.25;">${escapeHtml(state.user.full_name)}</div>
                        <div style="font-size:12.5px;opacity:.9;">${escapeHtml(state.user.residence_label)} · Verified</div>
                    </div>
                </div>
            </div>

            <div class="m-kpi-grid">
                <button type="button" class="m-kpi" data-jump="notices">
                    <div class="m-kpi-label">Estate Notices</div>
                    <div class="m-kpi-value">${stats.published_notices}</div>
                </button>
                <a href="${escapeHtml(endpoints.webPortal)}payments/" class="m-kpi" style="text-decoration:none;">
                    <div class="m-kpi-label">Unpaid Dues</div>
                    <div class="m-kpi-value">${stats.outstanding_dues}</div>
                </a>
                <a href="${escapeHtml(endpoints.webPortal)}notifications/" class="m-kpi" style="text-decoration:none;">
                    <div class="m-kpi-label">Unread Alerts</div>
                    <div class="m-kpi-value">${stats.unread_notifications}</div>
                </a>
                <a href="${escapeHtml(endpoints.webPortal)}committees/" class="m-kpi" style="text-decoration:none;">
                    <div class="m-kpi-label">Committees</div>
                    <div class="m-kpi-value">View</div>
                </a>
            </div>

            <div class="m-section-head">
                <h2>Latest Estate Notices</h2>
                <button type="button" class="m-link-btn" data-jump="notices">View All</button>
            </div>
            <div class="m-list" style="margin-bottom:14px;">
                ${latest_notices.length ? latest_notices.map((n, idx) => `
                    <div class="m-item" data-home-notice-idx="${idx}" style="cursor:pointer;">
                        <div class="m-item-top">
                            <span class="m-badge m-badge-green">${escapeHtml(n.category_label)}</span>
                            <span style="font-size:11.5px;color:var(--m-muted);">${escapeHtml(n.created_at)}</span>
                        </div>
                        <div style="font-weight:700;margin-top:6px;">${escapeHtml(n.title)}</div>
                        <div style="font-size:13px;color:var(--m-muted);margin-top:3px;white-space:pre-line;">${escapeHtml(n.body)}</div>
                    </div>
                `).join('') : '<div class="m-empty">No estate announcements published yet.</div>'}
            </div>

            ${renderApkDownloadCard(true)}
        `;

        els.content.querySelectorAll('[data-jump]').forEach((el) => {
            el.addEventListener('click', () => switchTab(el.dataset.jump));
        });
        els.content.querySelectorAll('[data-home-notice-idx]').forEach((el) => {
            el.addEventListener('click', () => showNoticeSheet(latest_notices[Number(el.dataset.homeNoticeIdx)]));
        });
        bindApkCardActions();
    }

    async function renderNoticesTab() {
        els.subTitle.textContent = 'Estate Notices';
        els.content.setAttribute('aria-busy', 'true');
        els.content.innerHTML = renderNoticesSkeleton();
        const params = new URLSearchParams();
        if (state.noticeCategory && state.noticeCategory !== 'all') params.set('category', state.noticeCategory);
        if (state.noticeQuery) params.set('q', state.noticeQuery);
        const res = await apiFetch(`${endpoints.notices}?${params.toString()}`);
        els.content.removeAttribute('aria-busy');
        if (res.status === 401) return renderLogin();
        if (res.status === 403 && res.data.code === 'pending_approval') return renderPendingNotice();
        if (!res.ok) {
            els.content.innerHTML = `<div class="m-alert m-alert-danger">${escapeHtml(res.data.error || 'Unable to load notices.')}</div>`;
            return;
        }
        state.noticesData = res.data;
        const { categories, items } = res.data;

        els.content.innerHTML = `
            <div class="m-field">
                <input class="m-input" type="search" id="mNoticeSearch" placeholder="Search announcements or events..." value="${escapeHtml(state.noticeQuery)}">
            </div>
            <div class="m-pills">
                ${categories.map((cat) => `
                    <button type="button" class="m-pill ${state.noticeCategory === cat.value ? 'active' : ''}" data-cat="${escapeHtml(cat.value)}">${escapeHtml(cat.label)}</button>
                `).join('')}
            </div>
            <div class="m-list">
                ${items.length ? items.map((n, idx) => `
                    <div class="m-item" data-notice-idx="${idx}" style="cursor:pointer;">
                        <div class="m-item-top">
                            <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                ${n.is_pinned ? '<span class="m-badge m-badge-amber">Pinned</span>' : ''}
                                <span class="m-badge m-badge-green">${escapeHtml(n.category_label)}</span>
                            </div>
                            <span style="font-size:11.5px;color:var(--m-muted);">${escapeHtml(n.created_at)}</span>
                        </div>
                        <div style="font-weight:700;font-size:15.5px;margin-top:8px;">${escapeHtml(n.title)}</div>
                        <div style="font-size:13.5px;color:var(--m-muted);margin-top:4px;white-space:pre-line;">${escapeHtml(n.body)}</div>
                    </div>
                `).join('') : '<div class="m-empty">No matching notices found.</div>'}
            </div>
        `;

        const searchEl = document.getElementById('mNoticeSearch');
        searchEl.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                state.noticeQuery = searchEl.value.trim();
                renderNoticesTab();
            }
        });
        els.content.querySelectorAll('[data-cat]').forEach((btn) => {
            btn.addEventListener('click', () => {
                state.noticeCategory = btn.dataset.cat;
                renderNoticesTab();
            });
        });
        els.content.querySelectorAll('[data-notice-idx]').forEach((el) => {
            el.addEventListener('click', () => showNoticeSheet(items[Number(el.dataset.noticeIdx)]));
        });
    }

    async function renderProfileTab() {
        els.subTitle.textContent = 'My Residence Profile';
        els.content.setAttribute('aria-busy', 'true');
        els.content.innerHTML = renderProfileSkeleton();
        const res = await apiFetch(endpoints.profile);
        els.content.removeAttribute('aria-busy');
        if (res.status === 401) return renderLogin();
        if (!res.ok) {
            els.content.innerHTML = `<div class="m-alert m-alert-danger">${escapeHtml(res.data.error || 'Unable to load profile.')}</div>`;
            return;
        }
        state.user = res.data.user;
        state.profileMeta = res.data;
        const u = state.user;

        els.content.innerHTML = `
            <div class="m-card">
                <form id="mProfileForm" enctype="multipart/form-data">
                    <div class="m-photo-row">
                        <span class="m-avatar" id="mProfilePreview">${u.profile_photo_url ? `<img src="${escapeHtml(u.profile_photo_url)}" alt="${escapeHtml(u.full_name)}">` : escapeHtml(u.initials)}</span>
                        <div style="min-width:0;flex:1;">
                            <div style="font-weight:700;">${escapeHtml(u.full_name)}</div>
                            <div style="font-size:12px;color:var(--m-muted);margin-bottom:6px;">${escapeHtml(u.role_summary)} · ${escapeHtml(u.approval_label)}</div>
                            <input type="file" id="mProfilePhoto" name="profile_photo" accept="image/*" style="max-width:100%;font-size:12.5px;">
                        </div>
                    </div>

                    <div class="m-field">
                        <label class="m-label" for="mFullName">Full Name</label>
                        <input class="m-input" id="mFullName" name="full_name" value="${escapeHtml(u.full_name)}" required>
                    </div>
                    <div class="m-row-2">
                        <div class="m-field">
                            <label class="m-label" for="mPhone">Phone Number</label>
                            <input class="m-input" id="mPhone" name="phone_number" value="${escapeHtml(u.phone_number)}" required>
                        </div>
                        <div class="m-field">
                            <label class="m-label" for="mEmail">Email</label>
                            <input class="m-input" id="mEmail" name="email" type="email" value="${escapeHtml(u.email)}">
                        </div>
                    </div>
                    <div class="m-row-2">
                        <div class="m-field">
                            <label class="m-label" for="mStreet">Street Name</label>
                            <input class="m-input" id="mStreet" name="street_name" list="mStreetList" value="${escapeHtml(u.street_name)}" required>
                            <datalist id="mStreetList">
                                ${res.data.streets.map((s) => `<option value="${escapeHtml(s)}">`).join('')}
                            </datalist>
                        </div>
                        <div class="m-field">
                            <label class="m-label" for="mHouse">House Number</label>
                            <input class="m-input" id="mHouse" name="house_number" value="${escapeHtml(u.house_number)}" required>
                        </div>
                    </div>
                    <div class="m-field">
                        <label class="m-label" for="mRel">Relationship to Property</label>
                        <select class="m-select" id="mRel" name="property_relationship">
                            ${res.data.relationships.map((r) => `<option value="${escapeHtml(r.value)}" ${u.property_relationship === r.value ? 'selected' : ''}>${escapeHtml(r.label)}</option>`).join('')}
                        </select>
                    </div>
                    <div id="mTenantFields" class="${u.property_relationship === 'tenant' ? '' : 'm-hidden'}" style="padding:12px;border:1px solid var(--m-border);border-radius:12px;background:var(--m-surface);margin-bottom:12px;">
                        <div class="m-field">
                            <label class="m-label" for="mLandlordName">Landlord Name</label>
                            <input class="m-input" id="mLandlordName" name="landlord_name" value="${escapeHtml(u.landlord_name)}">
                        </div>
                        <div class="m-row-2">
                            <div class="m-field" style="margin-bottom:0;">
                                <label class="m-label" for="mLandlordPhone">Landlord Phone</label>
                                <input class="m-input" id="mLandlordPhone" name="landlord_phone" value="${escapeHtml(u.landlord_phone)}">
                            </div>
                            <div class="m-field" style="margin-bottom:0;">
                                <label class="m-label" for="mHouseholdSize">Household Size</label>
                                <input class="m-input" id="mHouseholdSize" name="household_size" type="number" min="1" max="50" value="${escapeHtml(u.household_size || '')}">
                            </div>
                        </div>
                    </div>
                    <button type="submit" class="m-btn m-btn-primary" id="mProfileSaveBtn">Save Profile Changes</button>
                </form>
            </div>

            ${renderApkDownloadCard(false)}

            <div class="m-card" style="display:grid;gap:8px;">
                <a href="${escapeHtml(endpoints.webPortal)}" class="m-btn m-btn-secondary">Open Full Estate Web Portal</a>
                <button type="button" class="m-btn m-btn-danger" id="mLogoutBtn">Sign Out</button>
            </div>
        `;

        bindApkCardActions();

        const relSelect = document.getElementById('mRel');
        const tenantFields = document.getElementById('mTenantFields');
        relSelect.addEventListener('change', () => {
            tenantFields.classList.toggle('m-hidden', relSelect.value !== 'tenant');
        });

        const photoInput = document.getElementById('mProfilePhoto');
        const previewEl = document.getElementById('mProfilePreview');
        photoInput.addEventListener('change', function () {
            const file = this.files && this.files[0];
            if (!file || !file.type.startsWith('image/')) return;
            const reader = new FileReader();
            reader.onload = (ev) => {
                previewEl.innerHTML = `<img src="${ev.target.result}" alt="Preview">`;
            };
            reader.readAsDataURL(file);
        });

        document.getElementById('mProfileForm').addEventListener('submit', async (e) => {
            e.preventDefault();
            const btn = document.getElementById('mProfileSaveBtn');
            btn.disabled = true;
            btn.textContent = 'Saving...';
            const fd = new FormData(e.target);
            const saveRes = await apiFetch(endpoints.profile, { method: 'POST', body: fd });
            if (!saveRes.ok) {
                btn.disabled = false;
                btn.textContent = 'Save Profile Changes';
                showToast(saveRes.data.error || 'Could not save profile.');
                return;
            }
            state.user = saveRes.data.user;
            showToast('Profile saved');
            renderProfileTab();
        });

        document.getElementById('mLogoutBtn').addEventListener('click', handleLogout);
    }

    async function handleLogout() {
        await apiFetch(endpoints.logout, { method: 'POST' });
        state.user = null;
        state.apkDownload = null;
        state.iosProfile = null;
        showToast('Signed out');
        renderLogin();
    }

    async function loadActiveTab() {
        syncTabBar();
        if (!state.user) {
            renderLogin();
        } else if (state.tab === 'home') {
            await renderHomeTab();
        } else if (state.tab === 'notices') {
            await renderNoticesTab();
        } else if (state.tab === 'profile') {
            await renderProfileTab();
        }
        if (window.refreshAnimeScroll) {
            window.refreshAnimeScroll(els.content);
        }
    }

    function switchTab(tab) {
        state.tab = tab;
        loadActiveTab();
    }

    document.querySelectorAll('.m-tab').forEach((btn) => {
        btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    if (els.refreshBtn) {
        els.refreshBtn.addEventListener('click', () => loadActiveTab());
    }

    function isIosBrowser() {
        return /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
    }

    function isStandalone() {
        return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
    }

    function updateInstallVisibility() {
        if (!els.installBtn) return;
        if (isStandalone()) {
            els.installBtn.classList.add('m-hidden');
            return;
        }
        if (state.deferredInstallPrompt || isIosBrowser()) {
            els.installBtn.classList.remove('m-hidden');
        }
    }

    window.addEventListener('beforeinstallprompt', (e) => {
        e.preventDefault();
        state.deferredInstallPrompt = e;
        updateInstallVisibility();
    });

    if (els.installBtn) {
        els.installBtn.addEventListener('click', async () => {
            if (state.deferredInstallPrompt) {
                state.deferredInstallPrompt.prompt();
                await state.deferredInstallPrompt.userChoice;
                state.deferredInstallPrompt = null;
                updateInstallVisibility();
                return;
            }
            openIosInstallSheet();
        });
    }

    async function bootstrap(fromButton = false) {
        updateInstallVisibility();
        els.subTitle.innerHTML = '<span class="m-skeleton-header-sub" aria-label="Loading estate session"></span>';
        els.content.setAttribute('aria-busy', 'true');
        els.content.innerHTML = renderHomeSkeleton();
        const res = await apiFetch(endpoints.session);
        els.content.removeAttribute('aria-busy');
        if (!res.ok || !res.data.authenticated) {
            state.user = null;
            state.apkDownload = null;
            state.iosProfile = null;
            renderLogin();
            return;
        }
        state.user = res.data.user;
        state.apkDownload = res.data.apk_download || null;
        state.iosProfile = res.data.ios_profile || null;
        if (fromButton && state.user.is_approved_member) {
            state.tab = 'home';
            showToast('Account verified');
        } else if (!state.user.is_approved_member && state.tab === 'home') {
            state.tab = 'home';
        }
        await loadActiveTab();
    }

    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => null);
    }

    bootstrap();
})();
