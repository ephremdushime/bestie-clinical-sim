import React, { useEffect, useState } from 'react';
import { apiRequest, downloadAuthenticatedCsv } from '../utils/api';
import { getRoleMeta } from '../config/roles';
import { AlertBanner, EmptyState, PageHeader, StatusBadge } from '../components/ui/WorkspacePrimitives';

const PROVISIONABLE_ROLES_INST = [
    'medical_student',
    'nursing_student',
    'learner',
    'nurse',
    'doctor',
    'senior_doctor',
    'lab_scientist',
    'radiologist',
    'pharmacist',
    'educator',
    'clinical_supervisor',
    'hospital_admin',
    'institution_admin',
];

export default function AdminConsoleView({
    account,
    auditLogs,
    auditTotal,
    auditDept,
    setAuditDept,
    auditOutcome,
    setAuditOutcome,
    chainStatus,
    auditBusy,
    loadAuditLogs,
    institutions,
    tenantBusy,
    loadInstitutions,
    selectedTenantUsage,
    setSelectedTenantUsage,
    inspectTenantUsage,
    toggleTenantSuspension,
    onOpenScimModal,
    onError,
}) {
    const isPlatformAdmin = account?.role === 'platform_admin';
    const [tab, setTab] = useState(isPlatformAdmin ? 'tenants' : 'users');
    const [users, setUsers] = useState([]);
    const [userBusy, setUserBusy] = useState(false);

    // New user provisioning state
    const [newName, setNewName] = useState('');
    const [newEmail, setNewEmail] = useState('');
    const [newRole, setNewRole] = useState('educator');
    const [newPassword, setNewPassword] = useState('');
    const [newInstId, setNewInstId] = useState(account?.institution_id || 'inst-teaching-hospital');

    // New institution provisioning (platform_admin only)
    const [instName, setInstName] = useState('');
    const [instSlug, setInstSlug] = useState('');

    // SSO configuration state
    const [ssoInstId, setSsoInstId] = useState(account?.institution_id || '');
    const [ssoIdpType, setSsoIdpType] = useState('oidc');
    const [ssoIssuer, setSsoIssuer] = useState('');
    const [ssoAuthUrl, setSsoAuthUrl] = useState('');
    const [ssoTokenUrl, setSsoTokenUrl] = useState('');
    const [ssoClientId, setSsoClientId] = useState('');
    const [ssoDomainHint, setSsoDomainHint] = useState('');
    const [ssoDefaultRole, setSsoDefaultRole] = useState('medical_student');
    const [ssoStatusMsg, setSsoStatusMsg] = useState('');

    // WP1/WP5 Controlled Institutional Onboarding, Invitations & Password Recovery state
    const [policyInstId, setPolicyInstId] = useState(account?.institution_id || 'inst-teaching-hospital');
    const [regPolicy, setRegPolicy] = useState('approval_required');
    const [allowedDomainsText, setAllowedDomainsText] = useState('');
    const [policyStatusMsg, setPolicyStatusMsg] = useState('');
    const [inviteRole, setInviteRole] = useState('medical_student');
    const [inviteMaxUses, setInviteMaxUses] = useState(25);
    const [inviteLifetimeHours, setInviteLifetimeHours] = useState(168);
    const [generatedInvite, setGeneratedInvite] = useState(null);
    const [issuedReset, setIssuedReset] = useState(null);

    const loadUsers = async () => {
        setUserBusy(true);
        try {
            const d = await apiRequest('/admin/users');
            setUsers(d.users || []);
        } catch (e) {
            onError?.(e.message);
        } finally {
            setUserBusy(false);
        }
    };

    useEffect(() => {
        loadUsers();
        loadInstitutions();
        loadAuditLogs();
    }, []);

    const handleProvisionUser = async (e) => {
        e.preventDefault();
        setUserBusy(true);
        try {
            await apiRequest('/admin/users', {
                method: 'POST',
                body: JSON.stringify({
                    display_name: newName,
                    email: newEmail,
                    password: newPassword,
                    role: newRole,
                    institution_id: isPlatformAdmin && newRole !== 'platform_admin' ? newInstId : undefined,
                }),
            });
            setNewName('');
            setNewEmail('');
            setNewPassword('');
            await loadUsers();
        } catch (err) {
            onError?.(err.message);
        } finally {
            setUserBusy(false);
        }
    };

    const handleToggleUserStatus = async (u) => {
        setUserBusy(true);
        try {
            const nextStatus = u.status === 'active' ? 'disabled' : 'active';
            await apiRequest(`/admin/users/${u.user_id}`, {
                method: 'PATCH',
                body: JSON.stringify({ status: nextStatus }),
            });
            await loadUsers();
        } catch (err) {
            onError?.(err.message);
        } finally {
            setUserBusy(false);
        }
    };

    const handleRoleChange = async (userId, nextRole) => {
        setUserBusy(true);
        try {
            await apiRequest(`/admin/users/${userId}`, {
                method: 'PATCH',
                body: JSON.stringify({ role: nextRole }),
            });
            await loadUsers();
        } catch (err) {
            onError?.(err.message);
        } finally {
            setUserBusy(false);
        }
    };

    const handleCreateInstitution = async (e) => {
        e.preventDefault();
        try {
            await apiRequest('/admin/institutions', {
                method: 'POST',
                body: JSON.stringify({
                    name: instName,
                    institution_id: instSlug.trim() || undefined,
                }),
            });
            setInstName('');
            setInstSlug('');
            await loadInstitutions();
        } catch (err) {
            onError?.(err.message);
        }
    };

    const handleConfigureSso = async (e) => {
        e.preventDefault();
        setSsoStatusMsg('');
        try {
            await apiRequest('/admin/sso', {
                method: 'POST',
                body: JSON.stringify({
                    institution_id: isPlatformAdmin ? ssoInstId : account.institution_id,
                    idp_type: ssoIdpType,
                    issuer: ssoIssuer,
                    authorization_endpoint: ssoAuthUrl,
                    token_endpoint: ssoTokenUrl,
                    client_id: ssoClientId,
                    domain_hint: ssoDomainHint,
                    default_role: ssoDefaultRole,
                    is_active: true,
                }),
            });
            setSsoStatusMsg('IdP metadata saved. Note: Interactive SSO login remains fail-closed (HTTP 501) until cryptographic OIDC/SAML IdP verification is enabled.');
        } catch (err) {
            onError?.(err.message);
        }
    };

    const handleApprovePendingUser = async (u) => {
        setUserBusy(true);
        try {
            await apiRequest(`/admin/users/${u.user_id}`, {
                method: 'PATCH',
                body: JSON.stringify({ status: 'active' }),
            });
            await loadUsers();
        } catch (err) {
            onError?.(err.message);
        } finally {
            setUserBusy(false);
        }
    };

    const handleIssuePasswordReset = async (u) => {
        setUserBusy(true);
        setIssuedReset(null);
        try {
            const data = await apiRequest(`/admin/users/${u.user_id}/password-reset`, {
                method: 'POST',
            });
            setIssuedReset({
                email: u.email,
                displayName: u.display_name,
                token: data.reset_token,
                expiresAt: data.expires_at,
            });
        } catch (err) {
            onError?.(err.message);
        } finally {
            setUserBusy(false);
        }
    };

    const handleSaveOnboardingPolicy = async (e) => {
        e.preventDefault();
        setPolicyStatusMsg('');
        const targetInst = isPlatformAdmin ? policyInstId : account?.institution_id;
        if (!targetInst) return;
        const domains = allowedDomainsText
            .split(/[,\n]/)
            .map((d) => d.trim().toLowerCase())
            .filter(Boolean);
        try {
            await apiRequest(`/admin/institutions/${targetInst}/onboarding`, {
                method: 'PATCH',
                body: JSON.stringify({
                    registration_policy: regPolicy,
                    allowed_domains: domains,
                }),
            });
            setPolicyStatusMsg(`Onboarding policy updated to "${regPolicy}" for ${targetInst}.`);
            await loadInstitutions();
        } catch (err) {
            onError?.(err.message);
        }
    };

    const handleGenerateInviteCode = async (e) => {
        e.preventDefault();
        setGeneratedInvite(null);
        const targetInst = isPlatformAdmin ? policyInstId : account?.institution_id;
        if (!targetInst) return;
        try {
            const data = await apiRequest(`/admin/institutions/${targetInst}/invitations`, {
                method: 'POST',
                body: JSON.stringify({
                    role: inviteRole,
                    max_uses: Number(inviteMaxUses) || 1,
                    lifetime_hours: Number(inviteLifetimeHours) || 168,
                }),
            });
            setGeneratedInvite(data);
        } catch (err) {
            onError?.(err.message);
        }
    };

    const pendingUsers = users.filter((u) => u.status === 'pending_approval');
    const assignableRoles = isPlatformAdmin ? [...PROVISIONABLE_ROLES_INST, 'platform_admin'] : PROVISIONABLE_ROLES_INST;

    return (
        <div className="educator-page">
            <PageHeader
                eyebrow={isPlatformAdmin ? 'PLATFORM MULTI-TENANT GOVERNANCE' : 'INSTITUTIONAL ADMINISTRATION'}
                title={isPlatformAdmin ? 'Platform Governance Console' : `${account?.institution_name || 'Institution'} Administration`}
                description={isPlatformAdmin
                    ? 'Provision and govern institutional tenants, onboarding policies, learner invite codes, global user rosters, and cryptographic audit verification.'
                    : 'Approve pending learners, issue password recovery tokens, manage onboarding invitations, provision staff, and audit departmental events.'}
                actions={pendingUsers.length > 0 ? <StatusBadge variant="warning">{pendingUsers.length} pending approval</StatusBadge> : null}
            />

            <div className="sub-nav-tabs">
                {[
                    ['users', '👥 Users & Role Provisioning'],
                    ['tenants', isPlatformAdmin ? '🏢 Tenants & SCIM' : '🔐 SSO & SCIM Integration'],
                    ['audit', '🔒 Departmental Audit Trail'],
                ].map(([t, label]) => (
                    <button
                        key={t}
                        className={`sub-tab-btn ${tab === t ? 'active' : ''}`}
                        onClick={() => {
                            setTab(t);
                            if (t === 'users') loadUsers();
                            if (t === 'tenants') loadInstitutions();
                            if (t === 'audit') loadAuditLogs();
                        }}
                    >
                        {label}
                    </button>
                ))}
            </div>

            {tab === 'users' && (
                <div style={{ display: 'grid', gap: '16px' }}>
                    {pendingUsers.length > 0 && (
                        <AlertBanner variant="warning" title={`${pendingUsers.length} learner registration(s) awaiting institutional approval`}>
                            Review pending accounts in the roster below and select <b>Approve</b> to activate workspace access.
                        </AlertBanner>
                    )}

                    {issuedReset && (
                        <AlertBanner
                            variant="info"
                            title={`Single-use recovery token issued for ${issuedReset.displayName} (${issuedReset.email})`}
                            onDismiss={() => setIssuedReset(null)}
                            action={(
                                <button
                                    type="button"
                                    className="secondary small-btn"
                                    onClick={() => navigator.clipboard?.writeText(issuedReset.token)}
                                >
                                    Copy Token
                                </button>
                            )}
                        >
                            Share securely out-of-band (shown once, expires {issuedReset.expiresAt}):{' '}
                            <code style={{ userSelect: 'all', fontWeight: 700 }}>{issuedReset.token}</code>
                        </AlertBanner>
                    )}

                    <div className="educator-grid">
                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>ACCOUNT PROVISIONING</small><h2>Provision Faculty, Staff, or Learners</h2></div>
                        </div>
                        <form onSubmit={handleProvisionUser} style={{ display: 'grid', gap: '8px' }}>
                            <label className="field-label">Full name & title</label>
                            <input required value={newName} onChange={e => setNewName(e.target.value)} placeholder="e.g. Dr. Elena Rostova" />

                            <label className="field-label">Institutional email</label>
                            <input required type="email" value={newEmail} onChange={e => setNewEmail(e.target.value)} placeholder="elena.rostova@hospital.edu" />

                            <label className="field-label">Assigned isolated role</label>
                            <select value={newRole} onChange={e => setNewRole(e.target.value)}>
                                {assignableRoles.map(r => (
                                    <option key={r} value={r}>{getRoleMeta(r).label} ({r})</option>
                                ))}
                            </select>

                            {isPlatformAdmin && newRole !== 'platform_admin' && (
                                <>
                                    <label className="field-label">Target institution</label>
                                    <select value={newInstId} onChange={e => setNewInstId(e.target.value)}>
                                        {institutions.map(inst => (
                                            <option key={inst.institution_id} value={inst.institution_id}>{inst.name} ({inst.institution_id})</option>
                                        ))}
                                    </select>
                                </>
                            )}

                            <label className="field-label">Initial passkey (min 12 characters)</label>
                            <input required minLength={12} type="password" value={newPassword} onChange={e => setNewPassword(e.target.value)} placeholder="Minimum 12 characters" />

                            <button type="submit" className="primary full" disabled={userBusy || newPassword.length < 12}>
                                {userBusy ? 'Provisioning…' : 'Create Provisioned Account →'}
                            </button>
                        </form>
                    </section>

                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>DIRECTORY ROSTER</small><h2>Provisioned Accounts</h2></div>
                            <span className="count-chip">{users.length} accounts</span>
                        </div>
                        {users.length ? (
                            <div className="table-wrap">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Name</th>
                                            <th>Email</th>
                                            <th>Role</th>
                                            {isPlatformAdmin && <th>Institution</th>}
                                            <th>Status</th>
                                            <th>Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {users.map(u => (
                                            <tr key={u.user_id}>
                                                <td><b>{u.display_name}</b></td>
                                                <td><small>{u.email}</small></td>
                                                <td>
                                                    <select
                                                        value={u.role}
                                                        disabled={userBusy || u.user_id === account?.user_id}
                                                        onChange={e => handleRoleChange(u.user_id, e.target.value)}
                                                        style={{ fontSize: '12px', padding: '4px 6px' }}
                                                    >
                                                        {assignableRoles.map(r => (
                                                            <option key={r} value={r}>{getRoleMeta(r).label}</option>
                                                        ))}
                                                    </select>
                                                </td>
                                                {isPlatformAdmin && <td><small>{u.institution_id || 'Platform Global'}</small></td>}
                                                <td>
                                                    <span className={u.status === 'active' ? 'good-tag' : 'warn-tag'}>
                                                        {u.status}
                                                    </span>
                                                </td>
                                                <td>
                                                    {u.user_id !== account?.user_id && (
                                                        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                                                            {u.status === 'pending_approval' ? (
                                                                <button
                                                                    type="button"
                                                                    className="text-action"
                                                                    style={{ color: '#067647' }}
                                                                    disabled={userBusy}
                                                                    onClick={() => handleApprovePendingUser(u)}
                                                                >
                                                                    ✓ Approve
                                                                </button>
                                                            ) : (
                                                                <button
                                                                    type="button"
                                                                    className="text-action"
                                                                    style={{ color: u.status === 'active' ? '#b42318' : '#067647' }}
                                                                    disabled={userBusy}
                                                                    onClick={() => handleToggleUserStatus(u)}
                                                                >
                                                                    {u.status === 'active' ? 'Disable' : 'Activate'}
                                                                </button>
                                                            )}
                                                            {u.status === 'active' && (
                                                                <button
                                                                    type="button"
                                                                    className="text-action"
                                                                    disabled={userBusy}
                                                                    onClick={() => handleIssuePasswordReset(u)}
                                                                >
                                                                    Reset Token
                                                                </button>
                                                            )}
                                                        </div>
                                                    )}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <EmptyState title="No provisioned accounts" description="Provision faculty, clinical staff, or learners in your institutional scope." />
                        )}
                    </section>
                    </div>
                </div>
            )}

            {tab === 'tenants' && (
                <div style={{ display: 'grid', gap: '16px' }}>
                    <section className="panel">
                        <div className="panel-heading">
                            <div>
                                <small>ENTERPRISE GOVERNANCE</small>
                                <h2>{isPlatformAdmin ? 'Institutional Tenants & SCIM 2.0' : 'Institution Usage & SCIM 2.0 Tokens'}</h2>
                            </div>
                            <button className="secondary small-btn" onClick={loadInstitutions} disabled={tenantBusy}>
                                {tenantBusy ? 'Refreshing…' : '↻ Refresh'}
                            </button>
                        </div>

                        {isPlatformAdmin && (
                            <form onSubmit={handleCreateInstitution} style={{ display: 'flex', gap: '8px', marginBottom: '16px', flexWrap: 'wrap' }}>
                                <input required value={instName} onChange={e => setInstName(e.target.value)} placeholder="New University / Hospital Name" style={{ flex: 2, minWidth: '220px' }} />
                                <input value={instSlug} onChange={e => setInstSlug(e.target.value)} placeholder="Optional ID (e.g. inst-kigali-01)" style={{ flex: 1, minWidth: '160px' }} />
                                <button type="submit" className="primary small-btn">+ Create Institution</button>
                            </form>
                        )}

                        {selectedTenantUsage && (
                            <div style={{ margin: '0 0 20px', padding: '16px', borderRadius: '8px', background: '#f8fafc', border: '1px solid #cbd5e1' }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                                    <h3 style={{ margin: 0, fontSize: '16px' }}>
                                        {selectedTenantUsage.name} ({selectedTenantUsage.institution_id})
                                    </h3>
                                    <button className="secondary small-btn" onClick={() => setSelectedTenantUsage(null)}>✕ Close</button>
                                </div>
                                <div className="analytics-metric-grid" style={{ marginBottom: 0 }}>
                                    <div className="metric-card">
                                        <small>Provisioned Learners</small>
                                        <div className="metric-value">{selectedTenantUsage.student_count ?? 0}</div>
                                    </div>
                                    <div className="metric-card">
                                        <small>Faculty Members</small>
                                        <div className="metric-value">{selectedTenantUsage.faculty_count ?? 0}</div>
                                    </div>
                                    <div className="metric-card">
                                        <small>Clinical Sessions</small>
                                        <div className="metric-value">{selectedTenantUsage.total_sessions ?? 0}</div>
                                    </div>
                                    <div className="metric-card">
                                        <small>Audit Events</small>
                                        <div className="metric-value">{selectedTenantUsage.audit_events_count ?? 0}</div>
                                    </div>
                                </div>
                            </div>
                        )}

                        {institutions.length ? (
                            <div className="table-wrap">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Institution ID</th>
                                            <th>Institution Name</th>
                                            <th>Status</th>
                                            <th>Governance Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {institutions.map(inst => (
                                            <tr key={inst.institution_id}>
                                                <td><code>{inst.institution_id}</code></td>
                                                <td><b>{inst.name}</b></td>
                                                <td>
                                                    <span className={inst.status === 'active' ? 'good-tag' : 'warn-tag'}>
                                                        {String(inst.status || 'active').toUpperCase()}
                                                    </span>
                                                </td>
                                                <td>
                                                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                                                        <button className="text-action" onClick={() => inspectTenantUsage(inst.institution_id)}>Usage 📊</button>
                                                        {isPlatformAdmin && (
                                                            <button
                                                                className="text-action"
                                                                style={{ color: inst.status === 'active' ? '#dc2626' : '#16a34a' }}
                                                                onClick={() => toggleTenantSuspension(inst.institution_id, inst.status)}
                                                            >
                                                                {inst.status === 'active' ? 'Suspend' : 'Reactivate'}
                                                            </button>
                                                        )}
                                                        <button className="text-action" onClick={() => onOpenScimModal(inst.institution_id)}>
                                                            Issue SCIM Token 🔑
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        ) : (
                            <div className="empty-state">No institutions loaded.</div>
                        )}
                    </section>

                    <div className="educator-grid">
                        <section className="panel">
                            <div className="panel-heading">
                                <div><small>CONTROLLED LEARNER ONBOARDING</small><h2>Registration Policy & Verified Domains</h2></div>
                            </div>
                            {policyStatusMsg && <AlertBanner variant="success">{policyStatusMsg}</AlertBanner>}
                            <form onSubmit={handleSaveOnboardingPolicy} style={{ display: 'grid', gap: '10px' }}>
                                {isPlatformAdmin && (
                                    <div>
                                        <label className="field-label" htmlFor="policy-inst-select">Target Institution</label>
                                        <select id="policy-inst-select" value={policyInstId} onChange={(e) => setPolicyInstId(e.target.value)}>
                                            {institutions.map((inst) => (
                                                <option key={inst.institution_id} value={inst.institution_id}>{inst.name} ({inst.institution_id})</option>
                                            ))}
                                        </select>
                                    </div>
                                )}
                                <div>
                                    <label className="field-label" htmlFor="reg-policy-select">Onboarding Policy</label>
                                    <select id="reg-policy-select" value={regPolicy} onChange={(e) => setRegPolicy(e.target.value)}>
                                        <option value="approval_required">Administrator approval required</option>
                                        <option value="domain_verified">Verified institutional email domain</option>
                                        <option value="invite_only">Invitation code required</option>
                                        <option value="closed">Closed (admin provisioning only)</option>
                                    </select>
                                </div>
                                <div>
                                    <label className="field-label" htmlFor="allowed-domains-input">Verified email domains (comma-separated, e.g. ur.ac.rw, chuk.rw)</label>
                                    <input
                                        id="allowed-domains-input"
                                        value={allowedDomainsText}
                                        onChange={(e) => setAllowedDomainsText(e.target.value)}
                                        placeholder="ur.ac.rw, teaching-hospital.edu"
                                    />
                                </div>
                                <button type="submit" className="primary">Save Onboarding Policy →</button>
                            </form>
                        </section>

                        <section className="panel">
                            <div className="panel-heading">
                                <div><small>COHORT INVITATIONS</small><h2>Generate Learner Invitation Code</h2></div>
                            </div>
                            <form onSubmit={handleGenerateInviteCode} style={{ display: 'grid', gap: '10px' }}>
                                <div>
                                    <label className="field-label" htmlFor="invite-role-select">Learner Track</label>
                                    <select id="invite-role-select" value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}>
                                        <option value="medical_student">Medical Student</option>
                                        <option value="nursing_student">Nursing Student</option>
                                        <option value="learner">Clinical Learner</option>
                                    </select>
                                </div>
                                <div className="two-fields">
                                    <div>
                                        <label className="field-label" htmlFor="invite-max-uses">Max Uses</label>
                                        <input id="invite-max-uses" type="number" min="1" max="500" value={inviteMaxUses} onChange={(e) => setInviteMaxUses(e.target.value)} />
                                    </div>
                                    <div>
                                        <label className="field-label" htmlFor="invite-hours">Valid Hours</label>
                                        <input id="invite-hours" type="number" min="1" max="2160" value={inviteLifetimeHours} onChange={(e) => setInviteLifetimeHours(e.target.value)} />
                                    </div>
                                </div>
                                <button type="submit" className="primary">Generate Invitation Code →</button>
                            </form>
                            {generatedInvite && (
                                <div style={{ marginTop: '12px', padding: '12px', borderRadius: '8px', background: 'var(--status-success-bg)', border: '1px solid var(--status-success-border)' }}>
                                    <small style={{ display: 'block', fontWeight: 700, color: 'var(--status-success-text)' }}>
                                        INVITATION CODE (SHOWN ONCE · {generatedInvite.role} · {generatedInvite.max_uses} uses)
                                    </small>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', marginTop: '6px', flexWrap: 'wrap' }}>
                                        <code style={{ fontWeight: 800, fontSize: '15px', userSelect: 'all' }}>{generatedInvite.invite_code}</code>
                                        <button
                                            type="button"
                                            className="secondary small-btn"
                                            onClick={() => navigator.clipboard?.writeText(generatedInvite.invite_code)}
                                        >
                                            Copy Code
                                        </button>
                                    </div>
                                </div>
                            )}
                        </section>
                    </div>

                    <section className="panel">
                        <div className="panel-heading">
                            <div><small>FEDERATED IDENTITY (OIDC / SAML 2.0)</small><h2>Institutional SSO Metadata</h2></div>
                            <StatusBadge variant="warning">Disabled Pending Verified IdP</StatusBadge>
                        </div>
                        <AlertBanner variant="warning" title="Security Hardening Active">
                            Interactive SSO callback sign-in is disabled fail-closed (HTTP 501) until cryptographic OIDC Authorization Code + PKCE + JWKS signature verification is configured against your institutional IdP.
                        </AlertBanner>
                        {ssoStatusMsg && <AlertBanner variant="info">{ssoStatusMsg}</AlertBanner>}
                        <form onSubmit={handleConfigureSso} style={{ display: 'grid', gap: '10px' }}>
                            <div className="two-fields">
                                {isPlatformAdmin && (
                                    <div>
                                        <label className="field-label">Institution ID</label>
                                        <input required value={ssoInstId} onChange={e => setSsoInstId(e.target.value)} placeholder="inst-teaching-hospital" />
                                    </div>
                                )}
                                <div>
                                    <label className="field-label">Protocol</label>
                                    <select value={ssoIdpType} onChange={e => setSsoIdpType(e.target.value)}>
                                        <option value="oidc">OpenID Connect (OIDC)</option>
                                        <option value="saml">SAML 2.0</option>
                                    </select>
                                </div>
                                <div>
                                    <label className="field-label">Email Domain Hint</label>
                                    <input required value={ssoDomainHint} onChange={e => setSsoDomainHint(e.target.value)} placeholder="@university.edu" />
                                </div>
                            </div>
                            <div className="two-fields">
                                <div>
                                    <label className="field-label">Issuer URL</label>
                                    <input required value={ssoIssuer} onChange={e => setSsoIssuer(e.target.value)} placeholder="https://idp.university.edu" />
                                </div>
                                <div>
                                    <label className="field-label">Client ID</label>
                                    <input required value={ssoClientId} onChange={e => setSsoClientId(e.target.value)} placeholder="bestie-sim-client" />
                                </div>
                            </div>
                            <div className="two-fields">
                                <div>
                                    <label className="field-label">Authorization Endpoint</label>
                                    <input required value={ssoAuthUrl} onChange={e => setSsoAuthUrl(e.target.value)} placeholder="https://idp.university.edu/oauth2/authorize" />
                                </div>
                                <div>
                                    <label className="field-label">Token Endpoint</label>
                                    <input required value={ssoTokenUrl} onChange={e => setSsoTokenUrl(e.target.value)} placeholder="https://idp.university.edu/oauth2/token" />
                                </div>
                            </div>
                            <div>
                                <label className="field-label">JIT Default Provisioned Role</label>
                                <select value={ssoDefaultRole} onChange={e => setSsoDefaultRole(e.target.value)}>
                                    {PROVISIONABLE_ROLES_INST.map(r => (
                                        <option key={r} value={r}>{getRoleMeta(r).label} ({r})</option>
                                    ))}
                                </select>
                            </div>
                            <button type="submit" className="primary">Save SSO Federation Settings →</button>
                        </form>
                    </section>
                </div>
            )}

            {tab === 'audit' && (
                <section className="panel">
                    <div className="panel-heading">
                        <div>
                            <small>TAMPER-EVIDENT AUDIT TRAIL</small>
                            <h2>Departmental Audit Logs & Hash Verification</h2>
                        </div>
                        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                            <button className="secondary small-btn" onClick={() => loadAuditLogs()} disabled={auditBusy}>
                                {auditBusy ? 'Verifying…' : '↻ Refresh & Verify'}
                            </button>
                            <button
                                className="secondary small-btn"
                                onClick={() => downloadAuthenticatedCsv('/audit/export?format=csv', 'audit_export.csv').catch(e => onError?.(e.message))}
                            >
                                📥 Export CSV
                            </button>
                        </div>
                    </div>

                    <div style={{
                        margin: '0 0 16px',
                        padding: '12px 16px',
                        borderRadius: '8px',
                        background: (!chainStatus || chainStatus.is_valid) ? '#f0fdf4' : '#fef2f2',
                        border: `1px solid ${(!chainStatus || chainStatus.is_valid) ? '#86efac' : '#fca5a5'}`,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                    }}>
                        <div>
                            <b style={{ color: (!chainStatus || chainStatus.is_valid) ? '#166534' : '#991b1b', display: 'block', fontSize: '13px' }}>
                                {(!chainStatus || chainStatus.is_valid) ? '✓ SHA-256 Cryptographic Audit Hash Chain Intact' : '⚠ Cryptographic Tampering Detected'}
                            </b>
                            <small style={{ color: (!chainStatus || chainStatus.is_valid) ? '#15803d' : '#b91c1c' }}>
                                {chainStatus
                                    ? (chainStatus.is_valid
                                        ? `${chainStatus.verified_events_count} event(s) verified against Genesis block.`
                                        : chainStatus.reason)
                                    : 'Audit chain online.'}
                            </small>
                        </div>
                        <span style={{ fontSize: '11px', fontFamily: 'monospace', color: '#64748b' }}>
                            Head: {chainStatus?.chain_head_hash ? chainStatus.chain_head_hash.slice(0, 16) + '…' : '00000000…'}
                        </span>
                    </div>

                    <div style={{ display: 'flex', gap: '12px', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap' }}>
                        <div>
                            <label className="field-label">Department</label>
                            <select value={auditDept} onChange={e => { setAuditDept(e.target.value); loadAuditLogs(e.target.value, auditOutcome); }}>
                                <option value="all">All Departments</option>
                                <option value="resus">Resuscitation (ED)</option>
                                <option value="cardio">Cardiology</option>
                                <option value="pharmacy">Pharmacy</option>
                                <option value="lab">Clinical Laboratory</option>
                                <option value="radiology">Radiology & Imaging</option>
                                <option value="icu">Intensive Care Unit</option>
                                <option value="obs">Obstetrics & Maternity</option>
                                <option value="peds">Pediatrics</option>
                            </select>
                        </div>
                        <div>
                            <label className="field-label">Outcome</label>
                            <select value={auditOutcome} onChange={e => { setAuditOutcome(e.target.value); loadAuditLogs(auditDept, e.target.value); }}>
                                <option value="all">All Outcomes</option>
                                <option value="success">Success</option>
                                <option value="failure">Failure</option>
                                <option value="denied">Access Denied</option>
                            </select>
                        </div>
                        <div style={{ marginLeft: 'auto', fontSize: '13px', color: '#64748b' }}>
                            Total logged events: <b>{auditTotal}</b>
                        </div>
                    </div>

                    {auditLogs.length ? (
                        <div className="table-wrap">
                            <table>
                                <thead>
                                    <tr>
                                        <th>Timestamp</th>
                                        <th>Dept</th>
                                        <th>Actor</th>
                                        <th>Role</th>
                                        <th>Action</th>
                                        <th>Resource</th>
                                        <th>Outcome</th>
                                        <th>Hash</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {auditLogs.map(ev => (
                                        <tr key={ev.event_id}>
                                            <td><small>{new Date(ev.created_at).toLocaleString()}</small></td>
                                            <td><span className="count-chip" style={{ fontSize: '11px' }}>{ev.department || 'general'}</span></td>
                                            <td><b>{ev.actor_name || ev.actor_user_id || 'System'}</b></td>
                                            <td><small>{ev.actor_role || '—'}</small></td>
                                            <td><code>{ev.action}</code></td>
                                            <td><small>{ev.resource_type}{ev.resource_id ? `:${ev.resource_id}` : ''}</small></td>
                                            <td><span className={ev.outcome === 'success' ? 'good-tag' : 'warn-tag'}>{ev.outcome}</span></td>
                                            <td><code style={{ fontSize: '10px' }}>{ev.event_hash ? ev.event_hash.slice(0, 10) + '…' : '—'}</code></td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    ) : (
                        <div className="empty-state">No audit logs matching this filter.</div>
                    )}
                </section>
            )}
        </div>
    );
}
