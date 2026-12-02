import test from 'node:test';
import assert from 'node:assert/strict';
import {
    buildSmoothSvgPath,
    computeInsetRect,
    easePower3InOut,
    easePower3Out,
    formatClipInset,
    getTimeOfDayGreeting,
    resolveLiquidAxes,
} from './motion.js';

test('liquid pill easing curves satisfy boundary invariants and lead ahead of trail', () => {
    assert.equal(easePower3Out(0), 0);
    assert.equal(easePower3Out(1), 1);
    assert.equal(easePower3InOut(0), 0);
    assert.equal(easePower3InOut(1), 1);
    // At t=0.35, power3.out leading edge stretches ahead of power3.inOut trailing edge
    assert.ok(easePower3Out(0.35) > easePower3InOut(0.35));
});

test('computeInsetRect and resolveLiquidAxes pick leading/trailing edges correctly across directions', () => {
    const container = { top: 100, right: 500, bottom: 150, left: 100 };
    const tabA = { top: 104, right: 220, bottom: 146, left: 104 };
    const tabB = { top: 104, right: 360, bottom: 146, left: 230 };

    const from = computeInsetRect(container, tabA);
    const to = computeInsetRect(container, tabB);
    assert.deepEqual(from, { t: 4, r: 280, b: 4, l: 4 });
    assert.deepEqual(to, { t: 4, r: 140, b: 4, l: 130 });
    assert.match(formatClipInset(to, 10), /^inset\(4\.00px 140\.00px 4\.00px 130\.00px round 10px\)$/);

    // Moving right: right edge leads, left edge trails
    assert.deepEqual(resolveLiquidAxes(from, to), { vertical: false, lead: 'r', trail: 'l', cross: ['t', 'b'] });
    // Moving left: left edge leads, right edge trails
    assert.deepEqual(resolveLiquidAxes(to, from), { vertical: false, lead: 'l', trail: 'r', cross: ['t', 'b'] });
});

test('buildSmoothSvgPath builds valid cubic curve and closed area polygon', () => {
    const pts = [
        { x: 20, y: 120 },
        { x: 140, y: 80 },
        { x: 260, y: 40 },
    ];
    const { linePath, areaPath } = buildSmoothSvgPath(pts, 180);
    assert.ok(linePath.startsWith('M 20.0 120.0 C '));
    assert.ok(areaPath.endsWith('L 260.0 180.0 L 20.0 180.0 Z'));
});

test('getTimeOfDayGreeting returns morning, afternoon, and evening accurately', () => {
    assert.equal(getTimeOfDayGreeting(new Date('2026-12-02T08:30:00')), 'Good morning');
    assert.equal(getTimeOfDayGreeting(new Date('2026-12-02T14:00:00')), 'Good afternoon');
    assert.equal(getTimeOfDayGreeting(new Date('2026-12-02T20:15:00')), 'Good evening');
});
