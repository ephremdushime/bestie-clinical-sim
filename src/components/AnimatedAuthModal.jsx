import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiRequestWithMeta } from '../utils/api';
import './auth-modal.css';

export const ROLES = [
    { id: 'medical_student', name: 'Medical Student', desc: 'History, exam, orders & OSCE' },
    { id: 'nursing_student', name: 'Nursing Student', desc: 'Bedside vitals, nursing care & eMAR' },
    { id: 'learner', name: 'Clinical Learner', desc: 'General clinical training track' },
];

const FALLBACK_INSTITUTIONS = [
    {
        institution_id: 'inst-teaching-hospital',
        name: 'Apex Teaching Hospital & Simulation Center',
        registration_policy: 'approval_required',
        requires_invite: false,
        requires_approval: true,
    },
];

function policySummary(inst) {
    if (!inst) return null;
    const policy = inst.registration_policy || (inst.requires_invite ? 'invite_only' : 'approval_required');
    if (policy === 'invite_only') {
        return {
            title: 'Invitation code required',
            detail: 'Enter the learner invitation code provided by your institutional administrator to activate access immediately.',
        };
    }
    if (policy === 'domain_verified') {
        return {
            title: 'Verified institutional domain',
            detail: 'Use your verified institutional email domain (or an administrator invitation code) for immediate activation; other emails require administrator approval.',
        };
    }
    return {
        title: 'Administrator approval required',
        detail: 'Your account will be reviewed by your institutional administrator before workspace access is activated, unless you provide a valid invitation code.',
    };
}

function calcStrength(pwd) {
    if (!pwd) return { score: 0, label: 'Minimum 12 characters required', color: '#627d98' };
    let score = 0;
    if (pwd.length >= 8) score += 1;
    if (pwd.length >= 12) score += 2;
    if (/[A-Z]/.test(pwd)) score += 1;
    if (/[0-9]/.test(pwd)) score += 1;
    if (/[^A-Za-z0-9]/.test(pwd)) score += 1;

    if (pwd.length < 12) return { score: Math.min(score, 2), label: 'Too short (min 12 chars)', color: '#b42318' };
    if (score <= 3) return { score: 3, label: 'Fair (12+ chars)', color: '#b54708' };
    if (score <= 5) return { score: 4, label: 'Good security', color: '#147d85' };
    return { score: 5, label: 'Strong clinical passkey', color: '#067647' };
}

function readRememberedEmail() {
    try {
        return localStorage.getItem('bcsRememberedEmail') || '';
    } catch {
        return '';
    }
}

export default function AnimatedAuthModal({
    isOpen = true,
    onClose,
    onAuthenticated,
    defaultTab = 'login',
    canClose = true,
    sessionNotice = '',
    sessionVerifyError = '',
    onRetrySession = null,
}) {
    const initialTab = defaultTab === 'register' ? 'register' : 'login';
    const [mode, setMode] = useState(initialTab); // 'login' | 'register' | 'reset'
    const [isBusy, setIsBusy] = useState(false);
    const [error, setError] = useState('');
    const [infoMsg, setInfoMsg] = useState('');
    const [successMsg, setSuccessMsg] = useState('');
    const [pendingApproval, setPendingApproval] = useState(null);
    const [showPassword, setShowPassword] = useState(false);
    const [showResetPassword, setShowResetPassword] = useState(false);

    // Login form state
    const [loginEmail, setLoginEmail] = useState(() => readRememberedEmail());
    const [loginPassword, setLoginPassword] = useState('');
    const [rememberEmail, setRememberEmail] = useState(() => Boolean(readRememberedEmail()));

    // Registration form state
    const [regName, setRegName] = useState('');
    const [regEmail, setRegEmail] = useState('');
    const [regRole, setRegRole] = useState('medical_student');
    const [regInstitutionId, setRegInstitutionId] = useState('inst-teaching-hospital');
    const [regInviteCode, setRegInviteCode] = useState('');
    const [regPassword, setRegPassword] = useState('');
    const [regConfirmPassword, setRegConfirmPassword] = useState('');

    // Password recovery state
    const [resetEmail, setResetEmail] = useState(() => readRememberedEmail());
    const [resetToken, setResetToken] = useState('');
    const [resetNewPassword, setResetNewPassword] = useState('');
    const [resetConfirmPassword, setResetConfirmPassword] = useState('');

    // Institutions fetched from read-only /api/auth/institutions
    const [institutions, setInstitutions] = useState(FALLBACK_INSTITUTIONS);
    const [institutionsLoading, setInstitutionsLoading] = useState(false);

    const loginEmailInputRef = useRef(null);
    const regNameInputRef = useRef(null);
    const resetEmailInputRef = useRef(null);
    const tabRefs = useRef({});

    const selectedInstitution = useMemo(
        () => institutions.find((i) => i.institution_id === regInstitutionId) || institutions[0] || null,
        [institutions, regInstitutionId]
    );
    const selectedPolicy = useMemo(() => policySummary(selectedInstitution), [selectedInstitution]);
    const pwdStrength = useMemo(() => calcStrength(regPassword), [regPassword]);
    const resetPwdStrength = useMemo(() => calcStrength(resetNewPassword), [resetNewPassword]);

    // Fetch existing provisioned institutions (strictly read-only; no custom institution creation)
    useEffect(() => {
        if (!isOpen) return undefined;
        const controller = new AbortController();
        setInstitutionsLoading(true);
        apiRequestWithMeta('/auth/institutions', {
            timeoutMs: 5000,
            retries: 0,
            skipAuth: true,
            signal: controller.signal,
        })
            .then(({ data }) => {
                if (Array.isArray(data?.institutions) && data.institutions.length > 0) {
                    setInstitutions(data.institutions);
                    setRegInstitutionId((prev) =>
                        data.institutions.some((i) => i.institution_id === prev)
                            ? prev
                            : data.institutions[0].institution_id
                    );
                }
            })
            .catch(() => {
                // Retain default institutional entry if backend is momentarily unreachable
            })
            .finally(() => {
                if (!controller.signal.aborted) setInstitutionsLoading(false);
            });
        return () => controller.abort();
    }, [isOpen]);

    // Escape key handling when dialog is closable
    useEffect(() => {
        if (!isOpen || !canClose || !onClose) return undefined;
        const onKeyDown = (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                onClose();
            }
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [isOpen, canClose, onClose]);

    // Focus management when opening or switching view
    useEffect(() => {
        if (!isOpen) return;
        const target = mode === 'login'
            ? loginEmailInputRef.current
            : mode === 'register'
                ? regNameInputRef.current
                : resetEmailInputRef.current;
        if (target && typeof target.focus === 'function') {
            target.focus();
        }
    }, [isOpen, mode]);

    const switchMode = (nextMode) => {
        setMode(nextMode);
        setError('');
        setInfoMsg('');
        setSuccessMsg('');
        setPendingApproval(null);
    };

    const handleTabKeyDown = (e, currentTab) => {
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
            e.preventDefault();
            const next = currentTab === 'login' ? 'register' : 'login';
            switchMode(next);
            tabRefs.current[next]?.focus();
        }
    };

    const handleLoginSubmit = async (e) => {
        e?.preventDefault();
        setError('');
        setInfoMsg('');
        setSuccessMsg('');

        const cleanEmail = loginEmail.trim();
        if (!cleanEmail) {
            setError('Please enter your institutional or learner email address.');
            return;
        }
        if (!loginPassword) {
            setError('Please enter your password.');
            return;
        }

        setIsBusy(true);
        try {
            const { data } = await apiRequestWithMeta('/auth/login', {
                method: 'POST',
                skipAuth: true,
                timeoutMs: 15_000,
                body: JSON.stringify({ email: cleanEmail, password: loginPassword }),
            });

            if (!data?.access_token || !data?.user) {
                throw new Error('Unexpected authentication response from server.');
            }

            sessionStorage.setItem('bcsAccessToken', data.access_token);
            sessionStorage.setItem('bcsAccount', JSON.stringify(data.user));
            try {
                if (rememberEmail) {
                    localStorage.setItem('bcsRememberedEmail', cleanEmail);
                } else {
                    localStorage.removeItem('bcsRememberedEmail');
                }
            } catch {
                // Ignore storage quota / privacy mode errors
            }

            if (onAuthenticated) {
                onAuthenticated(data.user, data.access_token);
            }
        } catch (err) {
            if (err instanceof ApiError && err.status === 403 && /pending approval/i.test(err.message)) {
                setInfoMsg(err.message);
            } else {
                setError(err?.message || 'Unable to sign in. Please verify your credentials and try again.');
            }
        } finally {
            setIsBusy(false);
        }
    };

    const handleRegisterSubmit = async (e) => {
        e?.preventDefault();
        setError('');
        setInfoMsg('');
        setSuccessMsg('');
        setPendingApproval(null);

        const cleanName = regName.trim();
        const cleanEmail = regEmail.trim();
        const cleanInvite = regInviteCode.trim();

        if (cleanName.length < 2) {
            setError('Please enter your full name and clinical title.');
            return;
        }
        if (!cleanEmail || !cleanEmail.includes('@')) {
            setError('Please enter a valid institutional or learner email address.');
            return;
        }
        if (!selectedInstitution?.institution_id) {
            setError('Please select an existing affiliated institution.');
            return;
        }
        if (selectedInstitution.requires_invite && !cleanInvite) {
            setError('This institution requires a valid learner invitation code to register.');
            return;
        }
        if (regPassword.length < 12) {
            setError('Password must be at least 12 characters to meet clinical security standards.');
            return;
        }
        if (regPassword !== regConfirmPassword) {
            setError('Passwords do not match. Please verify both entries.');
            return;
        }

        setIsBusy(true);
        try {
            const payload = {
                display_name: cleanName,
                email: cleanEmail,
                password: regPassword,
                role: regRole,
                institution_id: selectedInstitution.institution_id,
                ...(cleanInvite ? { invite_code: cleanInvite } : {}),
            };

            const { status, data } = await apiRequestWithMeta('/auth/register', {
                method: 'POST',
                skipAuth: true,
                timeoutMs: 15_000,
                body: JSON.stringify(payload),
            });

            if (status === 202 || data?.approval_required || !data?.access_token) {
                setPendingApproval({
                    email: cleanEmail,
                    institutionName: selectedInstitution.name,
                    message: data?.message || 'Your registration has been submitted and is awaiting approval by your institutional administrator.',
                });
                setRegPassword('');
                setRegConfirmPassword('');
                return;
            }

            sessionStorage.setItem('bcsAccessToken', data.access_token);
            sessionStorage.setItem('bcsAccount', JSON.stringify(data.user));
            if (onAuthenticated) {
                onAuthenticated(data.user, data.access_token);
            }
        } catch (err) {
            setError(err?.message || 'Registration could not be completed. Please try again.');
        } finally {
            setIsBusy(false);
        }
    };

    const handleResetRequest = async (e) => {
        e?.preventDefault();
        setError('');
        setInfoMsg('');
        setSuccessMsg('');

        const cleanEmail = resetEmail.trim();
        if (!cleanEmail || !cleanEmail.includes('@')) {
            setError('Enter the email address associated with your account.');
            return;
        }

        setIsBusy(true);
        try {
            const { data } = await apiRequestWithMeta('/auth/password-reset/request', {
                method: 'POST',
                skipAuth: true,
                timeoutMs: 12_000,
                body: JSON.stringify({ email: cleanEmail }),
            });
            setInfoMsg(
                data?.message ||
                'If an active account matches this email, contact your institutional administrator for a single-use recovery token and enter it below.'
            );
        } catch (err) {
            setError(err?.message || 'Unable to submit password recovery request.');
        } finally {
            setIsBusy(false);
        }
    };

    const handleResetConfirm = async (e) => {
        e?.preventDefault();
        setError('');
        setInfoMsg('');
        setSuccessMsg('');

        if (resetToken.trim().length < 16) {
            setError('Enter the single-use recovery token issued by your institutional administrator.');
            return;
        }
        if (resetNewPassword.length < 12) {
            setError('New password must be at least 12 characters.');
            return;
        }
        if (resetNewPassword !== resetConfirmPassword) {
            setError('New passwords do not match.');
            return;
        }

        setIsBusy(true);
        try {
            const { data } = await apiRequestWithMeta('/auth/password-reset/confirm', {
                method: 'POST',
                skipAuth: true,
                timeoutMs: 15_000,
                body: JSON.stringify({
                    reset_token: resetToken.trim(),
                    new_password: resetNewPassword,
                }),
            });
            setResetToken('');
            setResetNewPassword('');
            setResetConfirmPassword('');
            setSuccessMsg(
                data?.message || 'Password updated and prior active sessions revoked. You may now sign in with your new password.'
            );
            setMode('login');
            if (resetEmail.trim()) setLoginEmail(resetEmail.trim());
        } catch (err) {
            setError(err?.message || 'Unable to confirm password reset. Verify your recovery token and try again.');
        } finally {
            setIsBusy(false);
        }
    };

    if (!isOpen) return null;

    return (
        <div
            className={`auth-overlay ${canClose ? 'auth-overlay--modal' : ''}`}
            role="dialog"
            aria-modal="true"
            aria-labelledby="auth-modal-title"
        >
            <div className={`auth-shell ${canClose ? 'auth-shell--compact' : ''}`}>
                {!canClose && (
                    <aside className="auth-brand-panel" aria-label="Institutional platform overview">
                        <div className="auth-brand-top">
                            <div className="auth-logo-lockup">
                                <span className="auth-logo-mark" aria-hidden="true">B</span>
                                <div className="auth-logo-text">
                                    <span className="auth-logo-name">BESTIE CLINICAL SIM</span>
                                    <span className="auth-logo-tagline">Virtual Clinical Teaching Hospital</span>
                                </div>
                            </div>

                            <h1 className="auth-brand-heading">
                                Structured clinical reasoning and OSCE preparation for medical education.
                            </h1>
                            <p className="auth-brand-copy">
                                Designed for university clinical programmes, teaching hospitals, and supervised health-professions cohorts.
                            </p>

                            <ul className="auth-feature-list">
                                <li className="auth-feature-item">
                                    <span className="auth-feature-dot" aria-hidden="true">✓</span>
                                    <span>Case-grounded standardized patient interviews, bedside exams, and diagnostic reasoning</span>
                                </li>
                                <li className="auth-feature-item">
                                    <span className="auth-feature-dot" aria-hidden="true">✓</span>
                                    <span>Institution-scoped educator exams, OSCE rubrics, and learner competency portfolios</span>
                                </li>
                                <li className="auth-feature-item">
                                    <span className="auth-feature-dot" aria-hidden="true">✓</span>
                                    <span>Role-isolated workspaces with tamper-evident clinical and governance audit trails</span>
                                </li>
                            </ul>
                        </div>

                        <div className="auth-brand-footer">
                            <strong>Educational Simulation Notice:</strong> All patient scenarios are fictional teaching cases. Do not enter real patient-identifiable data or use simulation results for clinical care.
                        </div>
                    </aside>
                )}

                <section className="auth-modal-card">
                    {canClose && onClose && (
                        <button
                            type="button"
                            className="auth-close-btn"
                            onClick={onClose}
                            aria-label="Close"
                            title="Close sign in"
                        >
                            ✕
                        </button>
                    )}

                    <div className="auth-header">
                        {!canClose && (
                            <div className="auth-mobile-brand">
                                <span className="auth-logo-mark" aria-hidden="true" style={{ width: 34, height: 34, fontSize: 16 }}>B</span>
                                <div>
                                    <div style={{ fontSize: 13.5, fontWeight: 800, color: '#10253d', letterSpacing: '0.02em' }}>BESTIE CLINICAL SIM</div>
                                    <div style={{ fontSize: 11.5, color: '#627d98' }}>Virtual Clinical Teaching Hospital</div>
                                </div>
                            </div>
                        )}
                        <div className="auth-brand-badge">Institutional Clinical Portal</div>
                        <h2 id="auth-modal-title" className="auth-title">
                            {mode === 'reset' ? 'Account Password Recovery' : 'Bestie Clinical Sim'}
                        </h2>
                        <p className="auth-subtitle">
                            {mode === 'login' && 'Sign in with your institutional account to access your clinical workspace.'}
                            {mode === 'register' && 'Register a learner account under an approved partner institution.'}
                            {mode === 'reset' && 'Request administrator guidance or complete recovery with a single-use token.'}
                        </p>
                    </div>

                    {mode !== 'reset' && (
                        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
                            <button
                                ref={(el) => { tabRefs.current.login = el; }}
                                type="button"
                                role="tab"
                                id="auth-tab-login"
                                aria-selected={mode === 'login'}
                                aria-controls="auth-panel-login"
                                className={`auth-tab-btn ${mode === 'login' ? 'active' : ''}`}
                                onClick={() => switchMode('login')}
                                onKeyDown={(e) => handleTabKeyDown(e, 'login')}
                            >
                                Sign In
                            </button>
                            <button
                                ref={(el) => { tabRefs.current.register = el; }}
                                type="button"
                                role="tab"
                                id="auth-tab-register"
                                aria-selected={mode === 'register'}
                                aria-controls="auth-panel-register"
                                className={`auth-tab-btn ${mode === 'register' ? 'active' : ''}`}
                                onClick={() => switchMode('register')}
                                onKeyDown={(e) => handleTabKeyDown(e, 'register')}
                            >
                                Create Account
                            </button>
                        </div>
                    )}

                    {/* Connection / Session / Validation Alerts */}
                    {sessionVerifyError && (
                        <div className="auth-alert auth-alert-warn" role="alert">
                            <span>{sessionVerifyError}</span>
                            {onRetrySession && (
                                <button
                                    type="button"
                                    className="auth-link"
                                    onClick={onRetrySession}
                                    style={{ whiteSpace: 'nowrap', flexShrink: 0 }}
                                >
                                    Retry verification
                                </button>
                            )}
                        </div>
                    )}

                    {!sessionVerifyError && sessionNotice && !error && !successMsg && !infoMsg && (
                        <div className="auth-alert auth-alert-warn" role="alert">
                            <span>{sessionNotice}</span>
                        </div>
                    )}

                    {error && (
                        <div className="auth-alert auth-alert-error" role="alert" aria-live="assertive">
                            <span>{error}</span>
                        </div>
                    )}

                    {infoMsg && (
                        <div className="auth-alert auth-alert-info" role="status" aria-live="polite">
                            <span>{infoMsg}</span>
                        </div>
                    )}

                    {successMsg && (
                        <div className="auth-alert auth-alert-success" role="status" aria-live="polite">
                            <span>{successMsg}</span>
                        </div>
                    )}

                    {/* TAB 1: SIGN IN */}
                    {mode === 'login' && (
                        <form
                            id="auth-panel-login"
                            role="tabpanel"
                            aria-labelledby="auth-tab-login"
                            className="auth-form"
                            onSubmit={handleLoginSubmit}
                            noValidate
                        >
                            <div className="auth-field">
                                <label className="auth-label" htmlFor="login-email">
                                    Institutional or Learner Email
                                </label>
                                <div className="auth-input-wrapper">
                                    <input
                                        ref={loginEmailInputRef}
                                        id="login-email"
                                        type="email"
                                        className="auth-input"
                                        placeholder="name@university-hospital.edu"
                                        autoComplete="username"
                                        value={loginEmail}
                                        onChange={(e) => setLoginEmail(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                </div>
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="login-password">
                                    <span>Password</span>
                                </label>
                                <div className="auth-input-wrapper">
                                    <input
                                        id="login-password"
                                        type={showPassword ? 'text' : 'password'}
                                        className="auth-input auth-input--with-action"
                                        placeholder="Enter your account password"
                                        autoComplete="current-password"
                                        value={loginPassword}
                                        onChange={(e) => setLoginPassword(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                    <button
                                        type="button"
                                        className="auth-toggle-pwd"
                                        onClick={() => setShowPassword((v) => !v)}
                                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                                        aria-pressed={showPassword}
                                    >
                                        {showPassword ? 'Hide' : 'Show'}
                                    </button>
                                </div>
                            </div>

                            <div className="auth-row-between">
                                <label className="auth-checkbox-label" htmlFor="login-remember">
                                    <input
                                        id="login-remember"
                                        type="checkbox"
                                        checked={rememberEmail}
                                        onChange={(e) => {
                                            const checked = e.target.checked;
                                            setRememberEmail(checked);
                                            if (!checked) {
                                                try { localStorage.removeItem('bcsRememberedEmail'); } catch { /* ignore */ }
                                            }
                                        }}
                                    />
                                    <span>Remember my email</span>
                                </label>

                                <button
                                    type="button"
                                    className="auth-link"
                                    onClick={() => {
                                        if (loginEmail.trim()) setResetEmail(loginEmail.trim());
                                        switchMode('reset');
                                    }}
                                >
                                    Forgot password?
                                </button>
                            </div>

                            <button
                                type="submit"
                                className="auth-submit-btn"
                                disabled={isBusy}
                                aria-busy={isBusy}
                            >
                                {isBusy ? 'Signing in…' : 'Sign In to Workspace'}
                            </button>

                            <div className="auth-institutional-note">
                                Faculty, clinical staff, and institutional administrators sign in with credentials provisioned by their Institutional Administrator.
                            </div>

                            <div className="auth-footer-prompt">
                                Medical or nursing student?{' '}
                                <button
                                    type="button"
                                    className="auth-link"
                                    onClick={() => switchMode('register')}
                                >
                                    Register learner account
                                </button>
                            </div>
                        </form>
                    )}

                    {/* TAB 2: LEARNER REGISTRATION */}
                    {mode === 'register' && pendingApproval && (
                        <div className="auth-pending-box" role="status" aria-live="polite">
                            <h3>Account Pending Institutional Approval</h3>
                            <p>{pendingApproval.message}</p>
                            <p>
                                <strong>Email:</strong> {pendingApproval.email}
                                <br />
                                <strong>Institution:</strong> {pendingApproval.institutionName}
                            </p>
                            <p>
                                Once your institutional administrator activates your account, return here to sign in.
                            </p>
                            <button
                                type="button"
                                className="auth-submit-btn"
                                onClick={() => {
                                    setLoginEmail(pendingApproval.email);
                                    switchMode('login');
                                }}
                            >
                                Return to Sign In
                            </button>
                        </div>
                    )}

                    {mode === 'register' && !pendingApproval && (
                        <form
                            id="auth-panel-register"
                            role="tabpanel"
                            aria-labelledby="auth-tab-register"
                            className="auth-form"
                            onSubmit={handleRegisterSubmit}
                            noValidate
                        >
                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-name">
                                    Full Name & Clinical Title
                                </label>
                                <input
                                    ref={regNameInputRef}
                                    id="reg-name"
                                    type="text"
                                    className="auth-input"
                                    placeholder="e.g. Aline Mukamana or Jean-Paul Habimana"
                                    autoComplete="name"
                                    value={regName}
                                    onChange={(e) => setRegName(e.target.value)}
                                    disabled={isBusy}
                                    required
                                />
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-email">
                                    University or Hospital Email
                                </label>
                                <input
                                    id="reg-email"
                                    type="email"
                                    className="auth-input"
                                    placeholder="student@university-hospital.edu"
                                    autoComplete="email"
                                    value={regEmail}
                                    onChange={(e) => setRegEmail(e.target.value)}
                                    disabled={isBusy}
                                    required
                                />
                            </div>

                            <div className="auth-field">
                                <span id="reg-role-label" className="auth-label">
                                    <span>Learner Track</span>
                                    <span className="auth-label-hint">Faculty & staff provisioned by admin</span>
                                </span>
                                <div className="auth-roles-grid" role="radiogroup" aria-labelledby="reg-role-label">
                                    {ROLES.map((r) => {
                                        const selected = regRole === r.id;
                                        return (
                                            <div
                                                key={r.id}
                                                className={`auth-role-card ${selected ? 'selected' : ''}`}
                                                onClick={() => setRegRole(r.id)}
                                                role="radio"
                                                aria-checked={selected}
                                                tabIndex={0}
                                                onKeyDown={(e) => {
                                                    if (e.key === 'Enter' || e.key === ' ') {
                                                        e.preventDefault();
                                                        setRegRole(r.id);
                                                    }
                                                }}
                                            >
                                                <div className="auth-role-card-name">{r.name}</div>
                                                <div className="auth-role-card-desc">{r.desc}</div>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-inst">
                                    <span>Partner Institution</span>
                                    {institutionsLoading && <span className="auth-label-hint">Loading…</span>}
                                </label>
                                <select
                                    id="reg-inst"
                                    className="auth-input"
                                    value={regInstitutionId}
                                    onChange={(e) => setRegInstitutionId(e.target.value)}
                                    disabled={isBusy}
                                >
                                    {institutions.map((inst) => (
                                        <option key={inst.institution_id} value={inst.institution_id}>
                                            {inst.name}
                                        </option>
                                    ))}
                                </select>

                                {selectedPolicy && (
                                    <div className="auth-policy-note">
                                        <strong>Onboarding policy — {selectedPolicy.title}:</strong> {selectedPolicy.detail}
                                    </div>
                                )}
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-invite-code">
                                    <span>Institutional Invitation Code</span>
                                    <span className="auth-label-hint">
                                        {selectedInstitution?.requires_invite ? 'Required' : 'Optional — activates immediately'}
                                    </span>
                                </label>
                                <input
                                    id="reg-invite-code"
                                    type="text"
                                    className="auth-input"
                                    placeholder="e.g. INV-XXXXXXXX"
                                    value={regInviteCode}
                                    onChange={(e) => setRegInviteCode(e.target.value)}
                                    disabled={isBusy}
                                    required={Boolean(selectedInstitution?.requires_invite)}
                                />
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-pwd">
                                    <span>Password</span>
                                    <span className="auth-label-hint">Min 12 characters</span>
                                </label>
                                <div className="auth-input-wrapper">
                                    <input
                                        id="reg-pwd"
                                        type={showPassword ? 'text' : 'password'}
                                        className="auth-input auth-input--with-action"
                                        placeholder="Minimum 12 characters"
                                        autoComplete="new-password"
                                        value={regPassword}
                                        onChange={(e) => setRegPassword(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                    <button
                                        type="button"
                                        className="auth-toggle-pwd"
                                        onClick={() => setShowPassword((v) => !v)}
                                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                                        aria-pressed={showPassword}
                                    >
                                        {showPassword ? 'Hide' : 'Show'}
                                    </button>
                                </div>

                                {regPassword && (
                                    <div className="auth-strength-meter">
                                        <div className="auth-strength-bar" aria-hidden="true">
                                            <div
                                                className="auth-strength-fill"
                                                style={{
                                                    width: `${(pwdStrength.score / 5) * 100}%`,
                                                    backgroundColor: pwdStrength.color,
                                                }}
                                            />
                                        </div>
                                        <div className="auth-strength-text">
                                            <span style={{ color: pwdStrength.color, fontWeight: 600 }}>{pwdStrength.label}</span>
                                            <span>{regPassword.length} / 12+ chars</span>
                                        </div>
                                    </div>
                                )}
                            </div>

                            <div className="auth-field">
                                <label className="auth-label" htmlFor="reg-confirm-pwd">
                                    Confirm Password
                                </label>
                                <input
                                    id="reg-confirm-pwd"
                                    type={showPassword ? 'text' : 'password'}
                                    className="auth-input"
                                    placeholder="Re-enter your password"
                                    autoComplete="new-password"
                                    value={regConfirmPassword}
                                    onChange={(e) => setRegConfirmPassword(e.target.value)}
                                    disabled={isBusy}
                                    required
                                />
                            </div>

                            <button
                                type="submit"
                                className="auth-submit-btn"
                                disabled={isBusy}
                                aria-busy={isBusy}
                            >
                                {isBusy ? 'Submitting registration…' : 'Complete Learner Registration'}
                            </button>

                            <div className="auth-footer-prompt">
                                Already have an account?{' '}
                                <button
                                    type="button"
                                    className="auth-link"
                                    onClick={() => switchMode('login')}
                                >
                                    Sign In
                                </button>
                            </div>
                        </form>
                    )}

                    {/* MODE 3: PASSWORD RECOVERY */}
                    {mode === 'reset' && (
                        <div className="auth-form">
                            <form className="auth-form" onSubmit={handleResetRequest} noValidate>
                                <div className="auth-field">
                                    <label className="auth-label" htmlFor="reset-email">
                                        Step 1 — Institutional Email
                                    </label>
                                    <input
                                        ref={resetEmailInputRef}
                                        id="reset-email"
                                        type="email"
                                        className="auth-input"
                                        placeholder="name@university-hospital.edu"
                                        autoComplete="email"
                                        value={resetEmail}
                                        onChange={(e) => setResetEmail(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                </div>
                                <button
                                    type="submit"
                                    className="auth-secondary-btn"
                                    disabled={isBusy}
                                >
                                    {isBusy ? 'Requesting guidance…' : 'Request Recovery Guidance'}
                                </button>
                            </form>

                            <hr className="auth-divider" />

                            <form className="auth-form" onSubmit={handleResetConfirm} noValidate>
                                <div className="auth-field">
                                    <label className="auth-label" htmlFor="reset-token">
                                        Step 2 — Administrator-Issued Recovery Token
                                    </label>
                                    <input
                                        id="reset-token"
                                        type="text"
                                        className="auth-input"
                                        placeholder="Paste single-use token (rst_...)"
                                        autoComplete="off"
                                        value={resetToken}
                                        onChange={(e) => setResetToken(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                </div>

                                <div className="auth-field">
                                    <label className="auth-label" htmlFor="reset-new-password">
                                        <span>New Password</span>
                                        <span className="auth-label-hint">Min 12 characters</span>
                                    </label>
                                    <div className="auth-input-wrapper">
                                        <input
                                            id="reset-new-password"
                                            type={showResetPassword ? 'text' : 'password'}
                                            className="auth-input auth-input--with-action"
                                            placeholder="Enter new password"
                                            autoComplete="new-password"
                                            value={resetNewPassword}
                                            onChange={(e) => setResetNewPassword(e.target.value)}
                                            disabled={isBusy}
                                            required
                                        />
                                        <button
                                            type="button"
                                            className="auth-toggle-pwd"
                                            onClick={() => setShowResetPassword((v) => !v)}
                                            aria-label={showResetPassword ? 'Hide new password' : 'Show new password'}
                                            aria-pressed={showResetPassword}
                                        >
                                            {showResetPassword ? 'Hide' : 'Show'}
                                        </button>
                                    </div>
                                    {resetNewPassword && (
                                        <div className="auth-strength-meter">
                                            <div className="auth-strength-bar" aria-hidden="true">
                                                <div
                                                    className="auth-strength-fill"
                                                    style={{
                                                        width: `${(resetPwdStrength.score / 5) * 100}%`,
                                                        backgroundColor: resetPwdStrength.color,
                                                    }}
                                                />
                                            </div>
                                            <div className="auth-strength-text">
                                                <span style={{ color: resetPwdStrength.color, fontWeight: 600 }}>{resetPwdStrength.label}</span>
                                                <span>{resetNewPassword.length} / 12+ chars</span>
                                            </div>
                                        </div>
                                    )}
                                </div>

                                <div className="auth-field">
                                    <label className="auth-label" htmlFor="reset-confirm-password">
                                        Confirm New Password
                                    </label>
                                    <input
                                        id="reset-confirm-password"
                                        type={showResetPassword ? 'text' : 'password'}
                                        className="auth-input"
                                        placeholder="Re-enter new password"
                                        autoComplete="new-password"
                                        value={resetConfirmPassword}
                                        onChange={(e) => setResetConfirmPassword(e.target.value)}
                                        disabled={isBusy}
                                        required
                                    />
                                </div>

                                <button
                                    type="submit"
                                    className="auth-submit-btn"
                                    disabled={isBusy}
                                    aria-busy={isBusy}
                                >
                                    {isBusy ? 'Updating password…' : 'Set New Password'}
                                </button>
                            </form>

                            <div className="auth-footer-prompt">
                                <button
                                    type="button"
                                    className="auth-link"
                                    onClick={() => switchMode('login')}
                                >
                                    ← Back to Sign In
                                </button>
                            </div>
                        </div>
                    )}
                </section>
            </div>
        </div>
    );
}
