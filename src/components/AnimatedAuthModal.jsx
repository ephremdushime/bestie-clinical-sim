import React, { useState, useEffect } from 'react';
import './auth-modal.css';
import MedicalStudentVrBackground from './MedicalStudentVrBackground';

const API_BASE = '/api';

export const ROLES = [
    { id: 'medical_student', name: 'Medical Student', icon: '🩺', desc: 'History, exam, orders & OSCE' },
    { id: 'nursing_student', name: 'Nursing Student', icon: '🩹', desc: 'Bedside vitals, nursing care & eMAR' },
    { id: 'learner', name: 'Clinical Learner', icon: '🎓', desc: 'General clinical training track' },
];

export default function AnimatedAuthModal({
    isOpen = true,
    onClose,
    onAuthenticated,
    onLaunchVr,
    defaultTab = 'login',
    canClose = true,
    sessionNotice = '',
    sessionVerifyError = '',
    onRetrySession = null,
}) {
    const [tab, setTab] = useState(defaultTab); // 'login' | 'register' | 'sso'
    const [shake, setShake] = useState(false);
    const [isBusy, setIsBusy] = useState(false);
    const [error, setError] = useState('');
    const [successMsg, setSuccessMsg] = useState('');
    const [showPassword, setShowPassword] = useState(false);

    // Login Form State
    const [loginEmail, setLoginEmail] = useState('');
    const [loginPassword, setLoginPassword] = useState('');
    const [rememberMe, setRememberMe] = useState(true);

    // Register Form State
    const [regName, setRegName] = useState('');
    const [regEmail, setRegEmail] = useState('');
    const [regRole, setRegRole] = useState('medical_student');
    const [regInstitutionId, setRegInstitutionId] = useState('inst-teaching-hospital');
    const [regCustomInst, setRegCustomInst] = useState('');
    const [regPassword, setRegPassword] = useState('');
    const [regConfirmPassword, setRegConfirmPassword] = useState('');

    // SSO Form State
    const [ssoEmailDomain, setSsoEmailDomain] = useState('');
    const [ssoLoading, setSsoLoading] = useState(false);
    const [ssoConfig, setSsoConfig] = useState(null);

    // Dynamic Institutions list
    const [institutions, setInstitutions] = useState([
        { institution_id: 'inst-teaching-hospital', name: 'Apex Teaching Hospital & Simulation Center' },
        { institution_id: 'inst-university-med', name: 'University Medical College & Health Sciences' },
        { institution_id: 'custom', name: '+ Other Affiliated Hospital / College' },
    ]);

    // Load available institutions on mount
    useEffect(() => {
        let mounted = true;
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 2500);
        fetch(API_BASE + '/auth/institutions', { signal: controller.signal })
            .then(res => res.ok ? res.json() : null)
            .then(data => {
                if (mounted && data?.institutions?.length) {
                    const instList = [...data.institutions];
                    if (!instList.some(i => i.institution_id === 'custom')) {
                        instList.push({ institution_id: 'custom', name: '+ Other Affiliated Hospital / College' });
                    }
                    setInstitutions(instList);
                }
            })
            .catch(() => { /* fallback to defaults */ })
            .finally(() => clearTimeout(timer));
        return () => {
            mounted = false;
            clearTimeout(timer);
            controller.abort();
        };
    }, []);

    const triggerShake = (errText) => {
        setError(errText);
        setShake(true);
        setTimeout(() => setShake(false), 450);
    };

    // Calculate Password Strength
    const calcStrength = (pwd) => {
        if (!pwd) return { score: 0, label: 'Enter password', color: '#64748b' };
        let score = 0;
        if (pwd.length >= 8) score += 1;
        if (pwd.length >= 12) score += 2; // Required for PBKDF2
        if (/[A-Z]/.test(pwd)) score += 1;
        if (/[0-9]/.test(pwd)) score += 1;
        if (/[^A-Za-z0-9]/.test(pwd)) score += 1;

        if (pwd.length < 12) return { score: Math.min(score, 2), label: 'Too short (min 12 chars)', color: '#ef4444' };
        if (score <= 3) return { score: 3, label: 'Fair (12+ chars)', color: '#f59e0b' };
        if (score <= 5) return { score: 4, label: 'Good security', color: '#10b981' };
        return { score: 5, label: 'Strong clinical passkey', color: '#00f2fe' };
    };

    const pwdStrength = calcStrength(regPassword);

    // Submit Sign In
    const handleLoginSubmit = async (e) => {
        e?.preventDefault();
        setError('');
        setSuccessMsg('');

        if (!loginEmail.trim()) return triggerShake('Please enter your institutional or personal email.');
        if (!loginPassword) return triggerShake('Please enter your account password.');

        setIsBusy(true);
        try {
            const resp = await fetch(API_BASE + '/auth/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email: loginEmail.trim(), password: loginPassword })
            });
            const data = await resp.json();
            if (!resp.ok) {
                throw new Error(data.detail || `Sign in failed (${resp.status})`);
            }

            sessionStorage.setItem('bcsAccessToken', data.access_token);
            sessionStorage.setItem('bcsAccount', JSON.stringify(data.user));
            if (rememberMe) {
                localStorage.setItem('bcsRememberedEmail', loginEmail.trim());
            }

            setSuccessMsg(`Welcome back, ${data.user.display_name}! Initializing simulation...`);
            setTimeout(() => {
                if (onAuthenticated) onAuthenticated(data.user, data.access_token);
            }, 150);
        } catch (err) {
            triggerShake(err.message || 'Authentication error.');
        } finally {
            setIsBusy(false);
        }
    };

    // Submit Registration
    const handleRegisterSubmit = async (e) => {
        e?.preventDefault();
        setError('');
        setSuccessMsg('');

        if (!regName.trim()) return triggerShake('Please enter your full name and clinical title.');
        if (!regEmail.trim() || !regEmail.includes('@')) return triggerShake('Please enter a valid email address.');
        if (regPassword.length < 12) return triggerShake('Password must be at least 12 characters to meet clinical security standards.');
        if (regPassword !== regConfirmPassword) return triggerShake('Passwords do not match. Please verify.');

        const chosenInstId = regInstitutionId === 'custom' ? 'inst-custom-' + Date.now().toString(36) : regInstitutionId;
        const chosenInstName = regInstitutionId === 'custom' ? (regCustomInst.trim() || 'Affiliated Clinical Institution') : undefined;

        setIsBusy(true);
        try {
            const resp = await fetch(API_BASE + '/auth/register', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    display_name: regName.trim(),
                    email: regEmail.trim(),
                    password: regPassword,
                    role: regRole,
                    institution_id: chosenInstId,
                    institution_name: chosenInstName,
                })
            });
            const data = await resp.json();
            if (!resp.ok) {
                throw new Error(data.detail || `Registration failed (${resp.status})`);
            }

            if (data.approval_required || !data.access_token) {
                setSuccessMsg(data.message || 'Registration submitted and awaiting institutional administrator approval.');
                return;
            }

            sessionStorage.setItem('bcsAccessToken', data.access_token);
            sessionStorage.setItem('bcsAccount', JSON.stringify(data.user));
            setSuccessMsg(`Account created successfully! Welcome, ${data.user.display_name}.`);

            setTimeout(() => {
                if (onAuthenticated) onAuthenticated(data.user, data.access_token);
            }, 150);
        } catch (err) {
            triggerShake(err.message || 'Registration failed.');
        } finally {
            setIsBusy(false);
        }
    };

    // SSO Lookup
    const handleSsoLookup = async (e) => {
        e?.preventDefault();
        setError('');
        if (!ssoEmailDomain.trim() || !ssoEmailDomain.includes('@')) {
            return triggerShake('Enter a full institutional email (e.g. resident@hospital.edu).');
        }

        setSsoLoading(true);
        setSsoConfig(null);
        try {
            const resp = await fetch(`${API_BASE}/auth/sso/lookup?email=${encodeURIComponent(ssoEmailDomain.trim())}`);
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || 'Institutional SSO lookup failed.');
            if (!data.sso_enabled) {
                throw new Error(data.message || 'No institutional SSO federation configured for this email domain.');
            }
            setSsoConfig(data);
            setSuccessMsg(`Federation verified: ${data.institution_name || 'Institutional Identity Provider'}`);
        } catch (err) {
            triggerShake(err.message || 'No SSO provider configured for this domain.');
        } finally {
            setSsoLoading(false);
        }
    };

    const handleSsoComplete = async () => {
        if (!ssoConfig?.institution_id) return;
        setSsoLoading(true);
        setError('');
        try {
            const initResp = await fetch(`${API_BASE}/auth/sso/login`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    institution_id: ssoConfig.institution_id,
                    redirect_uri: window.location.origin + '/auth/callback',
                }),
            });
            const initData = await initResp.json();
            if (!initResp.ok) throw new Error(initData.detail || 'Unable to initiate SSO session.');

            const cbResp = await fetch(`${API_BASE}/auth/sso/callback`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    state_token: initData.state_token,
                    code: 'sso-federated-auth-code',
                    assertion_claims: {
                        email: ssoEmailDomain.trim(),
                        name: ssoEmailDomain.trim().split('@')[0].replace(/[._]/g, ' '),
                    },
                }),
            });
            const cbData = await cbResp.json();
            if (!cbResp.ok) throw new Error(cbData.detail || 'Federated sign-in failed.');
            sessionStorage.setItem('bcsAccessToken', cbData.access_token);
            sessionStorage.setItem('bcsAccount', JSON.stringify(cbData.user));
            setSuccessMsg(`Authenticated via ${ssoConfig.institution_name}. Entering workspace...`);
            setTimeout(() => {
                if (onAuthenticated) onAuthenticated(cbData.user, cbData.access_token);
            }, 600);
        } catch (err) {
            triggerShake(err.message || 'Federated sign-in error.');
        } finally {
            setSsoLoading(false);
        }
    };

    if (!isOpen) return null;

    return (
        <div className="auth-overlay" role="dialog" aria-modal="true" aria-labelledby="auth-modal-title">
            {/* 3D Animated Medical Student Wearing VR Headset in Background */}
            <MedicalStudentVrBackground />

            {/* Glassmorphic Authentication Card */}
            <div className={`auth-modal-card ${shake ? 'shake' : ''}`}>
                <div className="auth-scanline-accent" />

                {canClose && onClose && (
                    <button
                        type="button"
                        className="auth-close-btn"
                        onClick={onClose}
                        title="Close sign in"
                        aria-label="Close"
                    >
                        ✕
                    </button>
                )}

                {/* Header */}
                <div className="auth-header">
                    <div className="auth-brand-badge">
                        <span>🥽</span> WebXR Immersive Clinical Suite
                    </div>
                    <h2 id="auth-modal-title" className="auth-title">
                        Bestie Clinical Sim
                    </h2>
                    <p className="auth-subtitle">
                        High-Fidelity Virtual Hospital, Spatial Telemetry & AI Patient Encounters
                    </p>
                </div>

                {/* Tab Switcher */}
                <div className="auth-tabs" role="tablist">
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'login'}
                        className={`auth-tab-btn ${tab === 'login' ? 'active' : ''}`}
                        onClick={() => { setTab('login'); setError(''); setSuccessMsg(''); }}
                    >
                        🔑 Sign In
                    </button>
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'register'}
                        className={`auth-tab-btn ${tab === 'register' ? 'active' : ''}`}
                        onClick={() => { setTab('register'); setError(''); setSuccessMsg(''); }}
                    >
                        ✨ Create Account
                    </button>
                    <button
                        type="button"
                        role="tab"
                        aria-selected={tab === 'sso'}
                        className={`auth-tab-btn ${tab === 'sso' ? 'active' : ''}`}
                        onClick={() => { setTab('sso'); setError(''); setSuccessMsg(''); }}
                    >
                        🏛️ Hospital SSO
                    </button>
                </div>

                {/* Feedback Alerts */}
                {sessionVerifyError && (
                    <div className="auth-alert-error" role="alert" style={{ marginBottom: '1.1rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.75rem', flexWrap: 'wrap' }}>
                        <span>⚠️ {sessionVerifyError}</span>
                        {onRetrySession && (
                            <button
                                type="button"
                                className="auth-link"
                                onClick={onRetrySession}
                                style={{ whiteSpace: 'nowrap' }}
                            >
                                Retry verification
                            </button>
                        )}
                    </div>
                )}
                {!sessionVerifyError && sessionNotice && !error && !successMsg && (
                    <div className="auth-alert-error" role="alert" style={{ marginBottom: '1.1rem' }}>
                        <span>ℹ️</span>
                        <span>{sessionNotice}</span>
                    </div>
                )}
                {error && (
                    <div className="auth-alert-error" role="alert" style={{ marginBottom: '1.1rem' }}>
                        <span>⚠️</span>
                        <span>{error}</span>
                    </div>
                )}
                {successMsg && (
                    <div className="auth-alert-success" role="status" style={{ marginBottom: '1.1rem' }}>
                        <span>✅</span>
                        <span>{successMsg}</span>
                    </div>
                )}

                {/* TAB 1: SIGN IN */}
                {tab === 'login' && (
                    <form className="auth-form" onSubmit={handleLoginSubmit}>
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="login-email">
                                Institutional or Learner Email
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">✉️</span>
                                <input
                                    id="login-email"
                                    type="email"
                                    className="auth-input"
                                    placeholder="doctor@teaching-hospital.edu"
                                    autoComplete="username"
                                    value={loginEmail}
                                    onChange={(e) => setLoginEmail(e.target.value)}
                                    required
                                />
                            </div>
                        </div>

                        <div className="auth-field">
                            <label className="auth-label" htmlFor="login-password">
                                <span>Password</span>
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">🔒</span>
                                <input
                                    id="login-password"
                                    type={showPassword ? 'text' : 'password'}
                                    className="auth-input"
                                    placeholder="••••••••••••"
                                    autoComplete="current-password"
                                    value={loginPassword}
                                    onChange={(e) => setLoginPassword(e.target.value)}
                                    required
                                />
                                <button
                                    type="button"
                                    className="auth-toggle-pwd"
                                    onClick={() => setShowPassword(!showPassword)}
                                    title={showPassword ? 'Hide password' : 'Show password'}
                                >
                                    {showPassword ? '🙈' : '👁️'}
                                </button>
                            </div>
                        </div>

                        <div style={{ fontSize: '0.78rem', color: '#94a3b8', background: 'rgba(30, 41, 59, 0.55)', border: '1px solid rgba(51, 65, 85, 0.7)', borderRadius: '8px', padding: '0.55rem 0.75rem', marginBottom: '0.5rem' }}>
                            Faculty, clinical staff, and administrators must sign in with credentials provisioned by their Institutional Administrator or Institutional SSO.
                        </div>

                        <button
                            type="submit"
                            className="auth-submit-btn"
                            disabled={isBusy}
                        >
                            {isBusy ? (
                                <><span>⏳</span> Signing In…</>
                            ) : (
                                <><span>🔑</span> Sign In to Role Workspace</>
                            )}
                        </button>

                        <div className="auth-footer-prompt">
                            Clinical student or trainee?{' '}
                            <button
                                type="button"
                                className="auth-link"
                                onClick={() => { setTab('register'); setError(''); }}
                            >
                                Register learner account
                            </button>
                        </div>
                    </form>
                )}

                {/* TAB 2: CREATE ACCOUNT (REGISTER) */}
                {tab === 'register' && (
                    <form className="auth-form" onSubmit={handleRegisterSubmit}>
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="reg-name">
                                Full Name & Professional Title
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">👤</span>
                                <input
                                    id="reg-name"
                                    type="text"
                                    className="auth-input"
                                    placeholder="e.g. Dr. Alex Mercer, MD or Sarah Connor, RN"
                                    value={regName}
                                    onChange={(e) => setRegName(e.target.value)}
                                    required
                                />
                            </div>
                        </div>

                        <div className="auth-field">
                            <label className="auth-label" htmlFor="reg-email">
                                Medical / University Email
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">✉️</span>
                                <input
                                    id="reg-email"
                                    type="email"
                                    className="auth-input"
                                    placeholder="alex.mercer@hospital.edu"
                                    autoComplete="username"
                                    value={regEmail}
                                    onChange={(e) => setRegEmail(e.target.value)}
                                    required
                                />
                            </div>
                        </div>

                        {/* Role Picker */}
                        <div className="auth-field">
                            <label className="auth-label">
                                Learner Track <small style={{ color: '#94a3b8', fontWeight: 400 }}>(Faculty & staff provisioned by admin)</small>
                            </label>
                            <div className="auth-roles-grid">
                                {ROLES.map((r) => (
                                    <div
                                        key={r.id}
                                        className={`auth-role-card ${regRole === r.id ? 'selected' : ''}`}
                                        onClick={() => setRegRole(r.id)}
                                        role="button"
                                        tabIndex={0}
                                        onKeyDown={(e) => e.key === 'Enter' && setRegRole(r.id)}
                                    >
                                        <span className="auth-role-card-icon">{r.icon}</span>
                                        <div>
                                            <div className="auth-role-card-name">{r.name}</div>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </div>

                        {/* Institution Affiliation */}
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="reg-inst">
                                Hospital / University Affiliation
                            </label>
                            <select
                                id="reg-inst"
                                className="auth-input"
                                style={{ paddingLeft: '1rem' }}
                                value={regInstitutionId}
                                onChange={(e) => setRegInstitutionId(e.target.value)}
                            >
                                {institutions.map((inst) => (
                                    <option key={inst.institution_id} value={inst.institution_id}>
                                        {inst.name}
                                    </option>
                                ))}
                            </select>

                            {regInstitutionId === 'custom' && (
                                <input
                                    type="text"
                                    className="auth-input"
                                    style={{ marginTop: '0.5rem', paddingLeft: '1rem' }}
                                    placeholder="Enter your Hospital or Medical School name"
                                    value={regCustomInst}
                                    onChange={(e) => setRegCustomInst(e.target.value)}
                                    required
                                />
                            )}
                        </div>

                        {/* Password */}
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="reg-pwd">
                                <span>Security Passkey (min 12 characters)</span>
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">🔒</span>
                                <input
                                    id="reg-pwd"
                                    type={showPassword ? 'text' : 'password'}
                                    className="auth-input"
                                    placeholder="Minimum 12 characters"
                                    value={regPassword}
                                    onChange={(e) => setRegPassword(e.target.value)}
                                    required
                                />
                                <button
                                    type="button"
                                    className="auth-toggle-pwd"
                                    onClick={() => setShowPassword(!showPassword)}
                                    title={showPassword ? 'Hide password' : 'Show password'}
                                >
                                    {showPassword ? '🙈' : '👁️'}
                                </button>
                            </div>

                            {/* Strength meter */}
                            {regPassword && (
                                <div className="auth-strength-meter">
                                    <div className="auth-strength-bar">
                                        <div
                                            className="auth-strength-fill"
                                            style={{
                                                width: `${(pwdStrength.score / 5) * 100}%`,
                                                backgroundColor: pwdStrength.color,
                                            }}
                                        />
                                    </div>
                                    <div className="auth-strength-text">
                                        <span style={{ color: pwdStrength.color }}>{pwdStrength.label}</span>
                                        <span>{regPassword.length} / 12+ chars</span>
                                    </div>
                                </div>
                            )}
                        </div>

                        {/* Confirm Password */}
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="reg-confirm-pwd">
                                Confirm Passkey
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">🔐</span>
                                <input
                                    id="reg-confirm-pwd"
                                    type={showPassword ? 'text' : 'password'}
                                    className="auth-input"
                                    placeholder="Re-enter your passkey"
                                    value={regConfirmPassword}
                                    onChange={(e) => setRegConfirmPassword(e.target.value)}
                                    required
                                />
                            </div>
                        </div>

                        <button
                            type="submit"
                            className="auth-submit-btn"
                            disabled={isBusy}
                        >
                            {isBusy ? (
                                <><span>⏳</span> Provisioning Clinical Workspace...</>
                            ) : (
                                <><span>✨</span> Complete Learner Registration</>
                            )}
                        </button>

                        <div className="auth-footer-prompt">
                            Already have an account?{' '}
                            <button
                                type="button"
                                className="auth-link"
                                onClick={() => { setTab('login'); setError(''); }}
                            >
                                Sign In
                            </button>
                        </div>
                    </form>
                )}

                {/* TAB 3: ENTERPRISE SSO */}
                {tab === 'sso' && (
                    <form className="auth-form" onSubmit={handleSsoLookup}>
                        <div className="auth-field">
                            <label className="auth-label" htmlFor="sso-email">
                                University or Health System Email
                            </label>
                            <div className="auth-input-wrapper">
                                <span className="auth-input-icon">🏛️</span>
                                <input
                                    id="sso-email"
                                    type="email"
                                    className="auth-input"
                                    placeholder="resident@hopkinsmedicine.org or student@nhs.net"
                                    value={ssoEmailDomain}
                                    onChange={(e) => setSsoEmailDomain(e.target.value)}
                                    required
                                />
                            </div>
                        </div>

                        <button
                            type="submit"
                            className="auth-submit-btn"
                            disabled={ssoLoading}
                        >
                            {ssoLoading ? 'Discovering IdP...' : 'Verify Institutional Federation'}
                        </button>

                        {ssoConfig && ssoConfig.sso_enabled && (
                            <div style={{ marginTop: '0.8rem', padding: '0.9rem', background: 'rgba(2, 132, 199, 0.15)', borderRadius: '10px', border: '1px solid rgba(56, 189, 248, 0.3)' }}>
                                <div style={{ fontWeight: 600, color: '#38bdf8', marginBottom: '0.4rem' }}>
                                    {ssoConfig.institution_name}
                                </div>
                                <div style={{ fontSize: '0.84rem', color: '#cbd5e1', marginBottom: '0.8rem' }}>
                                    Protocol: {String(ssoConfig.idp_type || 'OIDC').toUpperCase()} Verified Federation
                                </div>
                                <button
                                    type="button"
                                    className="auth-submit-btn"
                                    style={{ margin: 0 }}
                                    disabled={ssoLoading}
                                    onClick={handleSsoComplete}
                                >
                                    {ssoLoading ? 'Authenticating…' : 'Sign In via Institutional SSO ➔'}
                                </button>
                            </div>
                        )}

                        <div className="auth-footer-prompt">
                            Need help connecting your hospital federation?{' '}
                            <a
                                href="mailto:support@bestie-clinical-sim.edu"
                                className="auth-link"
                            >
                                Contact Hospital IT
                            </a>
                        </div>
                    </form>
                )}
            </div>
        </div>
    );
}
