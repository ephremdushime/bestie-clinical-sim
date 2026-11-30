import React, { useEffect } from 'react';

export function PageHeader({ eyebrow, title, description, actions = null }) {
    return (
        <header className="page-title ui-page-header">
            <div className="ui-page-header-copy">
                {eyebrow && <div className="eyebrow">{eyebrow}</div>}
                <h1>{title}</h1>
                {description && <p>{description}</p>}
            </div>
            {actions && <div className="ui-page-header-actions">{actions}</div>}
        </header>
    );
}

export function StatusBadge({ variant = 'neutral', children, className = '' }) {
    return (
        <span className={`ui-badge ui-badge--${variant} ${className}`.trim()}>
            {children}
        </span>
    );
}

export function AlertBanner({ variant = 'info', title = '', children, action = null, onDismiss = null }) {
    const isUrgent = variant === 'error' || variant === 'warning';
    return (
        <div
            className={`ui-alert ui-alert--${variant}`}
            role={isUrgent ? 'alert' : 'status'}
            aria-live={isUrgent ? 'assertive' : 'polite'}
        >
            <div className="ui-alert-body">
                {title && <strong className="ui-alert-title">{title}</strong>}
                <div className="ui-alert-content">{children}</div>
            </div>
            <div className="ui-alert-actions">
                {action}
                {onDismiss && (
                    <button
                        type="button"
                        className="ui-icon-btn"
                        onClick={onDismiss}
                        aria-label="Dismiss notice"
                    >
                        ✕
                    </button>
                )}
            </div>
        </div>
    );
}

export function EmptyState({ title, description, action = null }) {
    return (
        <div className="empty-state ui-empty-state">
            {title && <strong className="ui-empty-title">{title}</strong>}
            {description && <p className="ui-empty-desc">{description}</p>}
            {action && <div className="ui-empty-action">{action}</div>}
        </div>
    );
}

export function LoadingSkeleton({ lines = 3, cards = 0 }) {
    if (cards > 0) {
        return (
            <div className="ui-skeleton-grid" aria-busy="true" aria-label="Loading content">
                {Array.from({ length: cards }).map((_, idx) => (
                    <div key={idx} className="ui-skeleton-card">
                        <div className="ui-skeleton-line ui-skeleton-line--short" />
                        <div className="ui-skeleton-line ui-skeleton-line--title" />
                        <div className="ui-skeleton-line" />
                        <div className="ui-skeleton-line ui-skeleton-line--med" />
                    </div>
                ))}
            </div>
        );
    }
    return (
        <div className="ui-skeleton-stack" aria-busy="true" aria-label="Loading content">
            {Array.from({ length: lines }).map((_, idx) => (
                <div
                    key={idx}
                    className={`ui-skeleton-line ${idx === 0 ? 'ui-skeleton-line--title' : idx === lines - 1 ? 'ui-skeleton-line--med' : ''}`}
                />
            ))}
        </div>
    );
}

export function ConfirmDialog({
    isOpen,
    title,
    description,
    confirmLabel = 'Confirm',
    cancelLabel = 'Cancel',
    variant = 'primary',
    busy = false,
    onConfirm,
    onCancel,
}) {
    useEffect(() => {
        if (!isOpen) return undefined;
        const onKey = (e) => {
            if (e.key === 'Escape' && !busy) onCancel?.();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [isOpen, busy, onCancel]);

    if (!isOpen) return null;

    return (
        <div
            className="modal-overlay"
            role="dialog"
            aria-modal="true"
            aria-labelledby="ui-confirm-title"
            onClick={() => !busy && onCancel?.()}
        >
            <div className="modal-content ui-confirm-dialog" onClick={(e) => e.stopPropagation()}>
                <div className="modal-header">
                    <h3 id="ui-confirm-title" style={{ margin: 0 }}>{title}</h3>
                    <button
                        type="button"
                        className="ui-icon-btn"
                        disabled={busy}
                        onClick={onCancel}
                        aria-label="Close dialog"
                    >
                        ✕
                    </button>
                </div>
                <div className="modal-body">
                    <p style={{ margin: 0, color: 'var(--color-text-muted)', lineHeight: 1.55 }}>{description}</p>
                </div>
                <div className="modal-footer">
                    <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
                        {cancelLabel}
                    </button>
                    <button
                        type="button"
                        className={variant === 'danger' ? 'primary ui-btn-danger' : 'primary'}
                        disabled={busy}
                        onClick={onConfirm}
                    >
                        {busy ? 'Processing…' : confirmLabel}
                    </button>
                </div>
            </div>
        </div>
    );
}

export function ToastRegion({ toasts = [], onDismiss }) {
    if (!toasts.length) return null;
    return (
        <div className="ui-toast-region" aria-live="polite" aria-atomic="false">
            {toasts.map((t) => (
                <div key={t.id} className={`ui-toast ui-toast--${t.variant || 'info'}`} role="status">
                    <span>{t.message}</span>
                    {onDismiss && (
                        <button
                            type="button"
                            className="ui-icon-btn"
                            onClick={() => onDismiss(t.id)}
                            aria-label="Dismiss notification"
                        >
                            ✕
                        </button>
                    )}
                </div>
            ))}
        </div>
    );
}
