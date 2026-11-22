import test from 'node:test';
import assert from 'node:assert/strict';
import { VrProfiler } from './profiler.js';

test('VrProfiler instantiates with mobile Quest 3 performance budgets', () => {
  const mockRenderer = {
    info: {
      render: { calls: 42, triangles: 85000 },
      memory: { geometries: 35, textures: 28 },
    },
  };

  const profiler = new VrProfiler(mockRenderer, { targetRefreshRate: 72, drawCallBudget: 120, triangleBudget: 250000 });
  assert.equal(profiler.targetRefreshRate, 72);
  assert.equal(profiler.frameBudgetMs, 13.89);
  assert.equal(profiler.drawCallBudget, 120);
  assert.equal(profiler.triangleBudget, 250000);
  assert.equal(profiler.visible, true);
});

test('VrProfiler update calculates FPS, tracks history, and detects frame time spikes', () => {
  const mockRenderer = {
    info: {
      render: { calls: 64, triangles: 110000 },
      memory: { geometries: 40, textures: 30 },
    },
  };

  const profiler = new VrProfiler(mockRenderer, { targetRefreshRate: 72 });
  const t0 = 1000.0;
  profiler.lastTime = t0;

  // Simulate 37 frames over ~514 ms (~72 FPS)
  for (let i = 1; i <= 37; i++) {
    profiler.update(t0 + (i * 13.89));
  }

  assert.equal(profiler.fps, 72);
  assert.equal(profiler.fpsHistory.length, 1);
  assert.equal(profiler.fpsHistory[0], 72);
  assert.equal(profiler.getAverageFps(), 72);
  assert.equal(profiler.getP1LowFps(), 72);

  // Simulate a frame spike (25ms > 13.89ms budget)
  profiler.update(profiler.lastTime + 25);
  assert.ok(profiler.staleFrames >= 1);
});

test('VrProfiler getBenchmarkReport returns structured compliance metrics against mobile budgets', () => {
  const mockRenderer = {
    info: {
      render: { calls: 78, triangles: 145000 },
      memory: { geometries: 52, textures: 38 },
    },
  };

  const profiler = new VrProfiler(mockRenderer, { targetRefreshRate: 72, drawCallBudget: 120, triangleBudget: 250000 });
  profiler.fpsHistory = [72, 72, 71, 72, 70, 72];
  profiler.frameTimeHistory = [13.8, 13.9, 14.0, 13.7, 14.1, 13.8];

  const report = profiler.getBenchmarkReport();

  assert.equal(report.hardware_target, 'Meta Quest 3 / Quest 3S (Qualcomm Snapdragon XR2 Gen 2)');
  assert.equal(report.display_refresh_rate_hz, 72);
  assert.equal(report.fps.average, 71.5);
  assert.equal(report.fps.passed_target, true);
  assert.equal(report.rendering.draw_calls, 78);
  assert.equal(report.rendering.draw_calls_passed, true);
  assert.equal(report.rendering.triangles, 145000);
  assert.equal(report.rendering.triangles_passed, true);
  assert.equal(report.rendering.geometries_in_vram, 52);
  assert.equal(report.rendering.textures_in_vram, 38);
  assert.equal(report.overall_status, 'PASS');
});

test('VrProfiler toggleVisibility updates display state', () => {
  const mockRenderer = {
    info: { render: { calls: 50, triangles: 50000 }, memory: { geometries: 10, textures: 10 } },
  };
  const profiler = new VrProfiler(mockRenderer);
  assert.equal(profiler.visible, true);

  profiler.toggleVisibility();
  assert.equal(profiler.visible, false);

  profiler.toggleVisibility(true);
  assert.equal(profiler.visible, true);
});
