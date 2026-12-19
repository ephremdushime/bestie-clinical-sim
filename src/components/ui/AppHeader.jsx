import React, { useEffect, useRef } from 'react';

export default function AppHeader({
    account,
    roleMeta,
    vrPermitted,
    vrTargetCaseId,
    theme = 'light',
    onToggleTheme,
    mobileNavOpen,
    onToggleMobileNav,
    onBrandClick,
    accountMenuOpen,
    setAccountMenuOpen,
    onOpenPasswordModal,
    onOpenGovernanceModal,
    onSignOut,
}) {
    const menuWrapRef = useRef(null);

    useEffect(() => {
        if (!accountMenuOpen) return undefined;
        const onDocClick = (e) => {
            if (menuWrapRef.current && !menuWrapRef.current.contains(e.target)) {
                setAccountMenuOpen(false);
            }
        };
        const onKey = (e) => {
            if (e.key === 'Escape') setAccountMenuOpen(false);
        };
        document.addEventListener('mousedown', onDocClick);
        window.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onDocClick);
            window.removeEventListener('keydown', onKey);
        };
    }, [accountMenuOpen, setAccountMenuOpen]);

    return (
        <header className="topbar">
            <div className="topbar-left">
                <button
                    type="button"
                    className="mobile-menu-btn"
                    onClick={onToggleMobileNav}
                    aria-label={mobileNavOpen ? 'Close navigation menu' : 'Open navigation menu'}
                    aria-expanded={mobileNavOpen}
                    aria-controls="workspace-sidebar"
                >
                    <span aria-hidden="true">{mobileNavOpen ? '✕' : '☰'}</span>
                </button>

                <button type="button" className="brand" onClick={onBrandClick}>
                    <span className="brand-icon" aria-hidden="true">B</span>
                    <span className="brand-text">
                        <b>BESTIE CLINICAL SIM</b>
                        <small>{account.institution_name || 'Clinical Reasoning · Simulation · Assessment'}</small>
                    </span>
                </button>
            </div>

            <div className="top-actions" ref={menuWrapRef}>
                {onToggleTheme && (
                    <button
                        type="button"
                        className="secondary small-btn theme-toggle-btn"
                        onClick={onToggleTheme}
                        aria-pressed={theme === 'dark'}
                        aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
                        title={theme === 'dark' ? 'Switch to Clinical Daylight theme' : 'Switch to Obsidian Dark theme'}
                    >
                        <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
                        <span className="theme-toggle-label">{theme === 'dark' ? 'Light' : 'Dark'}</span>
                    </button>
                )}

                <span
                    className="topbar-role-badge"
                    style={{
                        background: roleMeta.badgeBg,
                        color: roleMeta.badgeColor,
                    }}
                >
                    {roleMeta.label}
                </span>

                {vrPermitted && (
                    <button
                        type="button"
                        className="vr-launch-btn small-btn topbar-vr-btn"
                        onClick={() => {
                            window.location.href = vrTargetCaseId
                                ? `/?vr=1&case=${encodeURIComponent(vrTargetCaseId)}`
                                : '/?vr=1';
                        }}
                    >
                        <span aria-hidden="true">🥽</span>
                        <span className="topbar-vr-label">Launch 3D / VR Bay</span>
                    </button>
                )}

                <button
                    type="button"
                    className="secondary small-btn topbar-account-btn"
                    onClick={() => setAccountMenuOpen((o) => !o)}
                    aria-controls="account-menu-panel"
                    aria-expanded={accountMenuOpen}
                    title="Account & Settings"
                >
                    <span className="topbar-account-name">{account.display_name}</span>
                    <span aria-hidden="true">▾</span>
                </button>

                {accountMenuOpen && (
                    <div id="account-menu-panel" className="account-dropdown" role="region" aria-label="Account actions">
                        <div className="account-dropdown-header">
                            <b>{account.display_name}</b>
                            <small>{account.email}</small>
                            <small className="account-dropdown-inst">
                                {account.institution_name || account.institution_id}
                            </small>
                        </div>
                        <button
                            type="button"
                            className="secondary small-btn"
                            onClick={() => {
                                setAccountMenuOpen(false);
                                onOpenPasswordModal();
                            }}
                        >
                            Change Password
                        </button>
                        <button
                            type="button"
                            className="secondary small-btn"
                            onClick={() => {
                                setAccountMenuOpen(false);
                                onOpenGovernanceModal();
                            }}
                        >
                            AI Governance & Ethics
                        </button>
                        <button
                            type="button"
                            className="secondary small-btn account-signout-btn"
                            onClick={onSignOut}
                        >
                            Sign Out
                        </button>
                    </div>
                )}
            </div>
        </header>
    );
}
