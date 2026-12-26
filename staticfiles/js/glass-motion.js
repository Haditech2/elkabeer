(function () {
    const prefersReduced =
        window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const finePointer =
        window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;

    const SCROLL_TARGETS = [
        '.page-header',
        '.action-alert-bar',
        '.core-action-tile',
        '.kpi-card',
        '.stat-card',
        '.ledger-cell',
        '.chart-card',
        '.card',
        '.stage-step',
        '.compact-item',
        '.timeline-item',
        '.chat-msg',
        '.filter-bar',
        '.receipt-sheet',
        'table.data-table tbody tr',
        '.m-hero-card',
        '.m-kpi',
        '.m-item',
        '.m-card',
        '.m-section-head',
        '.m-pills',
    ].join(',');

    const GLASS_SHEEN_TARGETS = [
        '.kpi-card',
        '.core-action-tile',
        '.stat-card',
        '.card',
        '.chart-card',
        '.m-kpi',
        '.m-hero-card',
        '.m-item',
        '.m-card',
    ].join(',');

    const GLASS_TILT_TARGETS = '.kpi-card, .core-action-tile, .stat-card, .m-kpi';
    const RIPPLE_TARGETS = '.btn, .btn-auth-primary, .core-action-tile, .sidebar-org-pill, .m-btn, .m-kpi, .m-pill';

    let scrollObserver = null;

    function animateCounter(el) {
        if (el.dataset.counted === '1') return;
        const raw = (el.textContent || '').trim();
        const match = raw.match(/^([^\d\-]*)([\d,]+(?:\.\d+)?)(.*)$/);
        if (!match) return;
        const prefix = match[1] || '';
        const numStr = match[2] || '';
        const suffix = match[3] || '';
        const target = parseFloat(numStr.replace(/,/g, ''));
        if (!Number.isFinite(target) || target === 0) return;

        el.dataset.counted = '1';
        const decimals = (numStr.split('.')[1] || '').length;
        const hasCommas = numStr.indexOf(',') !== -1;
        const duration = 560;
        const start = performance.now();

        function formatVal(val) {
            const fixed = decimals > 0 ? val.toFixed(decimals) : String(Math.round(val));
            if (!hasCommas) return prefix + fixed + suffix;
            const parts = fixed.split('.');
            parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
            return prefix + parts.join('.') + suffix;
        }

        function tick(now) {
            const t = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            el.textContent = formatVal(target * eased);
            if (t < 1) {
                requestAnimationFrame(tick);
            } else {
                el.textContent = raw;
            }
        }
        requestAnimationFrame(tick);
    }

    function revealElement(el, staggerIndex) {
        if (el.classList.contains('is-in-view')) return;
        const delay = Math.min(staggerIndex * 45, 320);
        el.style.setProperty('--anime-delay', delay + 'ms');
        el.classList.add('is-in-view');

        if (!prefersReduced) {
            el.querySelectorAll('.kpi-value, .stat-value, .ledger-value, .m-kpi-value').forEach(animateCounter);
            if (el.matches('.kpi-value, .stat-value, .ledger-value, .m-kpi-value')) {
                animateCounter(el);
            }
        }
    }

    function ensureObserver() {
        if (scrollObserver || typeof IntersectionObserver === 'undefined') return;
        scrollObserver = new IntersectionObserver(
            function (entries) {
                let batchIdx = 0;
                entries.forEach(function (entry) {
                    if (!entry.isIntersecting) return;
                    revealElement(entry.target, batchIdx++);
                    scrollObserver.unobserve(entry.target);
                });
            },
            { threshold: 0.04, rootMargin: '0px 0px -14px 0px' }
        );
    }

    function refreshAnimeScroll(scope) {
        const root = scope || document;
        const nodes = root.querySelectorAll(SCROLL_TARGETS);
        if (!nodes.length) return;

        if (prefersReduced || typeof IntersectionObserver === 'undefined') {
            nodes.forEach(function (el) {
                el.classList.add('anime-item', 'is-in-view');
            });
            return;
        }

        document.documentElement.classList.add('anime-ready');
        ensureObserver();

        let immediateIdx = 0;
        const vh = window.innerHeight || 800;
        nodes.forEach(function (el) {
            if (el.dataset.animeBound === '1') return;
            el.dataset.animeBound = '1';
            el.classList.add('anime-item');
            if (el.matches('.stage-step, .timeline-item, .chat-msg')) {
                el.classList.add('anime-slide-x');
            }

            const rect = el.getBoundingClientRect();
            if (rect.top < vh * 0.98) {
                revealElement(el, immediateIdx++);
            } else {
                scrollObserver.observe(el);
            }
        });
    }

    function initGlassInteractions() {
        if (prefersReduced || !finePointer) return;

        document.addEventListener(
            'pointermove',
            function (e) {
                const sheenEl = e.target.closest(GLASS_SHEEN_TARGETS);
                if (sheenEl) {
                    const rect = sheenEl.getBoundingClientRect();
                    const px = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 100;
                    const py = ((e.clientY - rect.top) / Math.max(1, rect.height)) * 100;
                    sheenEl.style.setProperty('--glass-x', px.toFixed(1) + '%');
                    sheenEl.style.setProperty('--glass-y', py.toFixed(1) + '%');

                    if (sheenEl.matches(GLASS_TILT_TARGETS)) {
                        const rx = ((py - 50) / 50) * -2.2;
                        const ry = ((px - 50) / 50) * 2.2;
                        sheenEl.style.transform =
                            'perspective(760px) rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg) translateY(-2px)';
                    }
                }

                const authShell = e.target.closest('.auth-frame');
                if (authShell) {
                    const rect = authShell.getBoundingClientRect();
                    const nx = (e.clientX - rect.left) / Math.max(1, rect.width) - 0.5;
                    const ny = (e.clientY - rect.top) / Math.max(1, rect.height) - 0.5;
                    const gateImg = authShell.querySelector('.auth-showcase-photo');
                    if (gateImg) {
                        gateImg.style.transform =
                            'scale(1.04) translate3d(' + (nx * -10).toFixed(1) + 'px, ' + (ny * -8).toFixed(1) + 'px, 0)';
                    }
                }
            },
            { passive: true }
        );

        document.addEventListener(
            'pointerout',
            function (e) {
                const tiltEl = e.target.closest(GLASS_TILT_TARGETS);
                if (tiltEl && (!e.relatedTarget || !tiltEl.contains(e.relatedTarget))) {
                    tiltEl.style.transform = '';
                }
                const authShell = e.target.closest('.auth-frame');
                if (authShell && (!e.relatedTarget || !authShell.contains(e.relatedTarget))) {
                    const gateImg = authShell.querySelector('.auth-showcase-photo');
                    if (gateImg) gateImg.style.transform = '';
                }
            },
            { passive: true }
        );
    }

    function initGlassRipples() {
        if (prefersReduced) return;
        document.addEventListener(
            'pointerdown',
            function (e) {
                const btn = e.target.closest(RIPPLE_TARGETS);
                if (!btn) return;
                const rect = btn.getBoundingClientRect();
                const size = Math.max(rect.width, rect.height) * 1.65;
                const ripple = document.createElement('span');
                ripple.className = 'glass-ripple';
                ripple.style.width = size + 'px';
                ripple.style.height = size + 'px';
                ripple.style.left = e.clientX - rect.left - size / 2 + 'px';
                ripple.style.top = e.clientY - rect.top - size / 2 + 'px';
                btn.classList.add('glass-ripple-host');
                btn.appendChild(ripple);
                setTimeout(function () {
                    ripple.remove();
                }, 560);
            },
            { passive: true }
        );
    }

    function initScrollProgress() {
        const bar = document.getElementById('scrollProgressBar');

        function updateScrollEffects() {
            const doc = document.documentElement;
            if (bar) {
                const maxScroll = Math.max(1, doc.scrollHeight - window.innerHeight);
                const pct = Math.min(100, Math.max(0, (window.scrollY / maxScroll) * 100));
                bar.style.transform = 'scaleX(' + (pct / 100).toFixed(4) + ')';
            }
            if (!prefersReduced) {
                const topbar = document.querySelector('.topbar');
                if (topbar) {
                    topbar.classList.toggle('is-scrolled', window.scrollY > 12);
                }
            }
        }

        window.addEventListener('scroll', updateScrollEffects, { passive: true });
        window.addEventListener('resize', updateScrollEffects, { passive: true });
        updateScrollEffects();
    }

    function initSkeletonNavigation() {
        const mainContent = document.getElementById('main-content');
        const skeletonHost = document.getElementById('portalNavSkeleton');
        if (!mainContent || !skeletonHost) return;

        let navTimer = null;

        function clearNavSkeleton() {
            if (navTimer) {
                clearTimeout(navTimer);
                navTimer = null;
            }
            mainContent.classList.remove('is-nav-loading');
            mainContent.removeAttribute('aria-busy');
        }

        window.addEventListener('pageshow', clearNavSkeleton);
        clearNavSkeleton();

        document.addEventListener('click', function (e) {
            if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
                return;
            }
            const link = e.target.closest('a[href]');
            if (!link) return;
            if (link.hasAttribute('download') || link.hasAttribute('data-no-skeleton')) return;
            const target = link.getAttribute('target');
            if (target && target !== '_self') return;
            const rawHref = link.getAttribute('href') || '';
            if (!rawHref || rawHref.startsWith('#') || rawHref.startsWith('mailto:') || rawHref.startsWith('tel:') || rawHref.startsWith('javascript:')) {
                return;
            }

            let url;
            try {
                url = new URL(link.href, window.location.href);
            } catch (err) {
                return;
            }
            if (url.origin !== window.location.origin) return;
            if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return;
            if (/\/(download|export|csv|pdf)\b|\.mobileconfig$/i.test(url.pathname)) return;

            mainContent.classList.add('is-nav-loading');
            mainContent.setAttribute('aria-busy', 'true');
            if (navTimer) clearTimeout(navTimer);
            navTimer = setTimeout(clearNavSkeleton, 7000);
        });
    }

    window.refreshAnimeScroll = refreshAnimeScroll;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () {
            refreshAnimeScroll();
            initGlassInteractions();
            initGlassRipples();
            initScrollProgress();
            initSkeletonNavigation();
        });
    } else {
        refreshAnimeScroll();
        initGlassInteractions();
        initGlassRipples();
        initScrollProgress();
        initSkeletonNavigation();
    }
})();
