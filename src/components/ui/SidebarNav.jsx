import React, { useEffect } from 'react';

export default function SidebarNav({
    account,
    roleMeta,
    navItems,
    activeView,
    onNavigate,
    session,
    currentCase,
    simState,
    vrPermitted,
    onOpenEncounter,
    mobileOpen,
    onCloseMobile,
}) {
    useEffect(() => {
        if (!mobileOpen) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape') onCloseMobile?.();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [mobileOpen, onCloseMobile]);

    return (
        <>
            {mobileOpen && (
                <div
                    className="mobile-nav-backdrop"
                    onClick={onCloseMobile}
                    aria-hidden="true"
                />
            )}
            <aside
                id="workspace-sidebar"
                className={`sidebar ${mobileOpen ? 'sidebar--mobile-open' : ''}`}
                aria-label={`${roleMeta.label} navigation`}
            >
                <div className="sidebar-mobile-head">
                    <div className="side-caption" style={{ margin: 0 }}>{roleMeta.track.toUpperCase()} WORKSPACE</div>
                    <button
                        type="button"
                        className="ui-icon-btn"
                        onClick={onCloseMobile}
                        aria-label="Close navigation menu"
                    >
                        ✕
                    </button>
                </div>

                <div className="side-caption side-caption--desktop">{roleMeta.track.toUpperCase()} WORKSPACE</div>
                <nav className="side-nav" aria-label="Workspace views">
                    {navItems.map(([k, icon, label]) => {
                        const isActive = activeView === k;
                        return (
                            <button
                                key={k}
                                type="button"
                                className={`side-nav-btn ${isActive ? 'active' : ''}`}
                                aria-current={isActive ? 'page' : undefined}
                                onClick={() => {
                                    onNavigate(k);
                                    onCloseMobile?.();
                                }}
                            >
                                <span className="side-nav-icon" aria-hidden="true">{icon}</span>
                                <span>{label}</span>
                            </button>
                        );
                    })}
                </nav>

                <div className="side-box">
                    <div className="side-box-label">Active Institutional Profile</div>
                    <div className="side-profile-info">
                        <b>{account.display_name}</b>
                        <div className="side-profile-role">{roleMeta.label}</div>
                        <div className="side-profile-inst">
                            {account.institution_name || account.institution_id}
                        </div>
                    </div>

                    {session && (
                        <div className="side-encounter-card">
                            <small className="side-encounter-id">ACTIVE ENCOUNTER #{session.session_id}</small>
                            <small className="side-encounter-title">{currentCase?.title || session.case_id}</small>
                            {simState?.news2 && (
                                <small
                                    className="side-encounter-news2"
                                    style={{ color: simState.news2.total >= 5 ? 'var(--status-danger-text)' : 'var(--status-success-text)' }}
                                >
                                    NEWS2: {simState.news2.total} · Clock T+{simState.clock}m
                                </small>
                            )}
                            <div className="side-encounter-actions">
                                <button
                                    type="button"
                                    className="secondary small-btn"
                                    onClick={() => {
                                        onOpenEncounter?.();
                                        onCloseMobile?.();
                                    }}
                                >
                                    Open Chart →
                                </button>
                                {vrPermitted && (
                                    <button
                                        type="button"
                                        className="vr-launch-btn small-btn"
                                        onClick={() => {
                                            window.location.href = `/?vr=1&case=${encodeURIComponent(session.case_id)}`;
                                        }}
                                    >
                                        🥽 Enter 3D / VR Bay
                                    </button>
                                )}
                            </div>
                        </div>
                    )}
                </div>
            </aside>
        </>
    );
}
