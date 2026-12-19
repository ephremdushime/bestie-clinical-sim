import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import {
  LEARNER_ROLES,
  EDUCATOR_ROLES,
  ADMIN_ROLES,
  SPECIALIST_QUEUE_ROLES,
  BEDSIDE_STAFF_ROLES,
  getDefaultViewForRole,
  getNavigationForRole,
  isViewAllowedForRole,
  canLaunchVr,
} from './roles.js';

const SRC_ROOT = path.resolve(import.meta.dirname, '..');

test('WP-13: no hidden administrative, educator, or specialist controls exposed to learners', () => {
  for (const role of LEARNER_ROLES) {
    const account = { role, permissions: ['session:create', 'session:read_own', 'portfolio:read_own'] };
    assert.equal(getDefaultViewForRole(account), 'home');

    const navKeys = getNavigationForRole(account, true).map(([k]) => k);
    for (const forbidden of ['admin', 'educator', 'hospital', 'worklist']) {
      assert.equal(navKeys.includes(forbidden), false, `Learner '${role}' must not see '${forbidden}' nav`);
      assert.equal(isViewAllowedForRole(account, forbidden, true), false, `Learner '${role}' must not access '${forbidden}' view`);
    }
    assert.equal(navKeys.includes('home'), true);
    assert.equal(navKeys.includes('portfolio'), true);
    assert.equal(canLaunchVr(account), true);
  }
});

test('WP-13: strict separation between educator, hospital_admin, specialist, and platform_admin UI views', () => {
  for (const role of EDUCATOR_ROLES) {
    const acc = { role };
    assert.equal(getDefaultViewForRole(acc), 'educator');
    assert.equal(isViewAllowedForRole(acc, 'admin', false), false);
    assert.equal(isViewAllowedForRole(acc, 'educator', false), true);
  }

  for (const role of ADMIN_ROLES) {
    const acc = { role };
    assert.equal(getDefaultViewForRole(acc), 'admin');
    assert.equal(isViewAllowedForRole(acc, 'educator', false), false);
    assert.equal(canLaunchVr(acc), false);
  }

  for (const role of SPECIALIST_QUEUE_ROLES) {
    const acc = { role };
    assert.equal(getDefaultViewForRole(acc), 'worklist');
    assert.equal(isViewAllowedForRole(acc, 'admin', false), false);
    assert.equal(isViewAllowedForRole(acc, 'educator', false), false);
    assert.equal(canLaunchVr(acc), false);
  }

  for (const role of BEDSIDE_STAFF_ROLES) {
    const acc = { role };
    assert.equal(getDefaultViewForRole(acc), 'hospital');
    assert.equal(isViewAllowedForRole(acc, 'admin', false), false);
    assert.equal(isViewAllowedForRole(acc, 'educator', false), false);
  }
});

test('WP-13: core frontend components enforce keyboard landmarks, ARIA semantics, reduced motion, 401 expiry, and simulation disclaimer', () => {
  const appSrc = fs.readFileSync(path.join(SRC_ROOT, 'App.jsx'), 'utf-8');
  const headerSrc = fs.readFileSync(path.join(SRC_ROOT, 'components', 'ui', 'AppHeader.jsx'), 'utf-8');
  const sidebarSrc = fs.readFileSync(path.join(SRC_ROOT, 'components', 'ui', 'SidebarNav.jsx'), 'utf-8');
  const primSrc = fs.readFileSync(path.join(SRC_ROOT, 'components', 'ui', 'WorkspacePrimitives.jsx'), 'utf-8');
  const portSrc = fs.readFileSync(path.join(SRC_ROOT, 'views', 'StudentPortfolioView.jsx'), 'utf-8');
  const cssSrc = fs.readFileSync(path.join(SRC_ROOT, 'styles.css'), 'utf-8');

  // Skip link & main landmark
  assert.match(appSrc, /href="#main-content"/);
  assert.match(appSrc, /<main id="main-content"/);
  assert.match(cssSrc, /\.skip-link:focus/);

  // Mid-session 401 session-expiry handler registered
  assert.match(appSrc, /setAuthInvalidHandler\(/);

  // Clear distinction between educational simulation feedback and real clinical advice / competency certification
  assert.match(appSrc, /Educational Simulation Only:/);
  assert.match(appSrc, /clinical competency certification/i);
  assert.doesNotMatch(portSrc, /FACULTY CERTIFICATIONS/);
  assert.doesNotMatch(portSrc, /earn faculty certification/i);

  // Keyboard accessibility on interactive XR card, non-nested case cards, and WAI-ARIA disclosure account menu
  assert.match(appSrc, /className="floating-card xr-float"[\s\S]*?role="button"[\s\S]*?tabIndex=\{0\}[\s\S]*?onKeyDown=/);
  assert.doesNotMatch(appSrc, /className=\{`case-card[\s\S]{0,160}role="button"/);
  assert.match(headerSrc, /aria-controls="account-menu-panel"/);
  assert.match(headerSrc, /role="region" aria-label="Account actions"/);
  assert.match(sidebarSrc, /aria-current=\{isActive \? 'page' : undefined\}/);
  assert.match(primSrc, /role=\{isUrgent \? 'alert' : 'status'\}/);
  assert.match(primSrc, /aria-modal="true"/);

  // Focus-visible & prefers-reduced-motion CSS support
  assert.match(cssSrc, /:focus-visible/);
  assert.match(cssSrc, /@media \(prefers-reduced-motion: reduce\)/);

  // Frontend fallback catalog includes all 12 built-in cases (consistent with backend)
  const catalogMatch = appSrc.match(/const catalog = \[([\s\S]*?)\];/);
  assert.ok(catalogMatch);
  const ids = [...catalogMatch[1].matchAll(/id:\s*'([^']+)'/g)].map((m) => m[1]);
  assert.equal(ids.length, 12, `Expected 12 cases in fallback catalog, found ${ids.length}`);
});
