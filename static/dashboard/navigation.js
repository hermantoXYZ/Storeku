const workspace = document.querySelector('.workspace');

if (workspace) {
    const mobile = window.matchMedia('(max-width: 720px)');
    const sidebar = workspace.querySelector('#workspace-sidebar');
    const openButton = workspace.querySelector('[data-sidebar-open]');
    const closeButton = workspace.querySelector('[data-sidebar-close]');
    const collapseButton = workspace.querySelector('[data-sidebar-collapse]');
    const collapseIcon = collapseButton.querySelector('i');
    const backdrop = workspace.querySelector('[data-sidebar-backdrop]');
    const topbar = workspace.querySelector('.workspace-topbar');
    const main = workspace.querySelector('.workspace-main');
    const groups = sidebar.querySelectorAll('[data-sidebar-group]');
    const preferenceKey = 'storeku.dashboard.sidebar-collapsed';
    let desktopCollapsed = false;
    let drawerOpen = false;

    try {
        desktopCollapsed = localStorage.getItem(preferenceKey) === 'true';
    } catch {
        // Sidebar controls still work when browser storage is unavailable.
    }

    function renderDesktopSidebar() {
        const compact = !mobile.matches && desktopCollapsed;
        const label = compact ? 'Perluas sidebar' : 'Ciutkan sidebar';
        workspace.classList.toggle('workspace-sidebar-compact', compact);
        collapseButton.setAttribute('aria-expanded', String(!compact));
        collapseButton.setAttribute('aria-label', label);
        collapseButton.title = label;
        collapseIcon.className = compact ? 'ri-arrow-right-double-line' : 'ri-arrow-left-double-line';

        if (compact) groups.forEach(group => { group.open = false; });
    }

    function setDrawer(open, restoreFocus = false) {
        drawerOpen = mobile.matches && open;
        workspace.classList.toggle('workspace-drawer-open', drawerOpen);
        document.body.classList.toggle('workspace-drawer-open', drawerOpen);
        openButton.setAttribute('aria-expanded', String(drawerOpen));
        backdrop.hidden = !drawerOpen;
        sidebar.inert = mobile.matches && !drawerOpen;
        topbar.inert = drawerOpen;
        main.inert = drawerOpen;

        if (drawerOpen) {
            sidebar.setAttribute('role', 'dialog');
            sidebar.setAttribute('aria-modal', 'true');
            closeButton.focus();
        } else {
            sidebar.removeAttribute('role');
            sidebar.removeAttribute('aria-modal');
            if (restoreFocus) openButton.focus();
        }
    }

    function saveDesktopPreference() {
        renderDesktopSidebar();
        try {
            localStorage.setItem(preferenceKey, String(desktopCollapsed));
        } catch {
            // A current-page toggle does not depend on this preference being saved.
        }
    }

    function syncViewport() {
        const previousFocus = document.activeElement;
        openButton.hidden = !mobile.matches;
        closeButton.hidden = !mobile.matches;
        collapseButton.hidden = mobile.matches;
        setDrawer(false);
        renderDesktopSidebar();

        if (mobile.matches && sidebar.contains(previousFocus)) {
            openButton.focus();
        } else if (!mobile.matches && (previousFocus === closeButton || previousFocus === openButton)) {
            collapseButton.focus();
        }
    }

    openButton.addEventListener('click', () => setDrawer(true));
    closeButton.addEventListener('click', () => setDrawer(false, true));
    backdrop.addEventListener('click', () => setDrawer(false, true));
    collapseButton.addEventListener('click', () => {
        desktopCollapsed = !desktopCollapsed;
        saveDesktopPreference();
    });
    groups.forEach(group => {
        group.querySelector('summary').addEventListener('click', () => {
            if (!mobile.matches && desktopCollapsed) {
                desktopCollapsed = false;
                saveDesktopPreference();
            }
        });
    });

    document.addEventListener('keydown', event => {
        if (!drawerOpen) return;

        if (event.key === 'Escape') {
            event.preventDefault();
            setDrawer(false, true);
        } else if (event.key === 'Tab') {
            const controls = [...sidebar.querySelectorAll('a[href], button:not([disabled]), summary')]
                .filter(control => control.getClientRects().length);
            const first = controls[0];
            const last = controls[controls.length - 1];

            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    workspace.classList.add('workspace-sidebar-ready');
    syncViewport();
    mobile.addEventListener('change', syncViewport);
}
