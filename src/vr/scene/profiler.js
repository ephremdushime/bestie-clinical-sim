import * as THREE from 'three';

/**
 * High-precision real-time VR & Desktop performance profiler for Meta Quest 3/3S benchmarking.
 * Part VIII Section 12 of the Bestie Virtual Teaching Hospital protocol.
 *
 * Tracks:
 *   - Instantaneous, running average, and 1% percentile low FPS (target: >= 72 Hz).
 *   - Frame time in milliseconds (target: <= 13.88 ms at 72 Hz; <= 11.11 ms at 90 Hz).
 *   - Draw call count via renderer.info.render.calls (mobile budget: <= 120 calls).
 *   - Visible triangle count via renderer.info.render.triangles (mobile budget: <= 250,000 tris).
 *   - Texture and geometry memory allocations in VRAM.
 *   - Stale frame counter and frame drop ratio.
 *
 * Exposes getBenchmarkReport() for automated test suites and physical headset telemetry logging.
 */
export class VrProfiler {
  constructor(renderer, { targetRefreshRate = 72, drawCallBudget = 120, triangleBudget = 250000 } = {}) {
    this.renderer = renderer;
    this.targetRefreshRate = targetRefreshRate;
    this.frameBudgetMs = parseFloat((1000 / targetRefreshRate).toFixed(2));
    this.drawCallBudget = drawCallBudget;
    this.triangleBudget = triangleBudget;

    this.canvas = typeof document !== 'undefined' ? document.createElement('canvas') : { getContext: () => null };
    this.canvas.width = 280;
    this.canvas.height = 140;
    this.ctx = this.canvas.getContext ? this.canvas.getContext('2d') : null;

    if (this.ctx) {
      this.texture = new THREE.CanvasTexture(this.canvas);
      this.texture.colorSpace = THREE.SRGBColorSpace;
      const geo = new THREE.PlaneGeometry(0.26, 0.13);
      const mat = new THREE.MeshBasicMaterial({
        map: this.texture,
        transparent: true,
        opacity: 0.94,
        depthTest: false,
      });
      this.mesh = new THREE.Mesh(geo, mat);
      this.mesh.renderOrder = 9999;
      this.mesh.position.set(-0.65, 1.85, -1.05);
      this.mesh.rotation.y = 0.45;
    } else {
      this.texture = null;
      this.mesh = new THREE.Group();
    }

    // Telemetry tracking state
    this.lastTime = typeof performance !== 'undefined' ? performance.now() : Date.now();
    this.frameCount = 0;
    this.totalFrames = 0;
    this.staleFrames = 0;
    this.fps = targetRefreshRate;
    this.fpsHistory = [];
    this.frameTimeHistory = [];
    this.frameTimeMs = this.frameBudgetMs;
    this.maxFrameTimeMs = this.frameBudgetMs;
    this.visible = true;

    // Attach to global window for external benchmarking harness when in browser
    if (typeof window !== 'undefined') {
      window.__BESTIE_VR_PROFILER__ = this;
      window.getVrBenchmarkReport = () => this.getBenchmarkReport();
    }
  }

  update(now = (typeof performance !== 'undefined' ? performance.now() : Date.now())) {
    this.frameCount++;
    this.totalFrames++;

    const delta = now - this.lastTime;
    if (delta > 0) {
      const instantFrameMs = delta / this.frameCount;
      if (instantFrameMs > this.frameBudgetMs) {
        this.staleFrames++;
      }
      this.maxFrameTimeMs = Math.max(this.maxFrameTimeMs, instantFrameMs);
    }

    if (delta >= 500) {
      const calculatedFps = Math.round((this.frameCount * 1000) / delta);
      this.fps = calculatedFps;
      this.frameTimeMs = parseFloat((delta / this.frameCount).toFixed(1));

      this.fpsHistory.push(calculatedFps);
      if (this.fpsHistory.length > 300) {
        this.fpsHistory.shift();
      }

      this.frameTimeHistory.push(this.frameTimeMs);
      if (this.frameTimeHistory.length > 300) {
        this.frameTimeHistory.shift();
      }

      this.frameCount = 0;
      this.lastTime = now;
      this.renderTelemetry();
    }
  }

  getAverageFps() {
    if (this.fpsHistory.length === 0) return this.fps;
    const sum = this.fpsHistory.reduce((a, b) => a + b, 0);
    return parseFloat((sum / this.fpsHistory.length).toFixed(1));
  }

  getP1LowFps() {
    if (this.fpsHistory.length === 0) return this.fps;
    const sorted = [...this.fpsHistory].sort((a, b) => a - b);
    const index = Math.max(0, Math.floor(sorted.length * 0.01));
    return sorted[index];
  }

  getAverageFrameTimeMs() {
    if (this.frameTimeHistory.length === 0) return this.frameTimeMs;
    const sum = this.frameTimeHistory.reduce((a, b) => a + b, 0);
    return parseFloat((sum / this.frameTimeHistory.length).toFixed(2));
  }

  toggleVisibility(forced = null) {
    this.visible = forced !== null ? !!forced : !this.visible;
    if (this.mesh) {
      this.mesh.visible = this.visible;
    }
    return this.visible;
  }

  getBenchmarkReport() {
    const avgFps = this.getAverageFps();
    const p1Low = this.getP1LowFps();
    const avgFrameTime = this.getAverageFrameTimeMs();
    const info = this.renderer?.info || { render: { calls: 0, triangles: 0 }, memory: { geometries: 0, textures: 0 } };

    const calls = info.render.calls || 0;
    const triangles = info.render.triangles || 0;
    const geometries = info.memory?.geometries || 0;
    const textures = info.memory?.textures || 0;

    const drawCallsPass = calls <= this.drawCallBudget;
    const trianglesPass = triangles <= this.triangleBudget;
    const fpsPass = avgFps >= (this.targetRefreshRate - 3);
    const staleRate = this.totalFrames > 0 ? parseFloat(((this.staleFrames / this.totalFrames) * 100).toFixed(2)) : 0.0;

    return {
      hardware_target: 'Meta Quest 3 / Quest 3S (Qualcomm Snapdragon XR2 Gen 2)',
      display_refresh_rate_hz: this.targetRefreshRate,
      frame_budget_ms: this.frameBudgetMs,
      draw_call_budget: this.drawCallBudget,
      triangle_budget: this.triangleBudget,
      samples_count: this.fpsHistory.length,
      fps: {
        instantaneous: this.fps,
        average: avgFps,
        p1_low: p1Low,
        target_refresh_rate_hz: this.targetRefreshRate,
        passed_target: fpsPass,
      },
      frame_time: {
        average_ms: avgFrameTime,
        max_ms: parseFloat(this.maxFrameTimeMs.toFixed(2)),
        budget_ms: this.frameBudgetMs,
        stale_frames_count: this.staleFrames,
        stale_frame_percentage: staleRate,
        passed_stale_threshold: staleRate <= 1.0,
      },
      rendering: {
        draw_calls: calls,
        draw_call_budget: this.drawCallBudget,
        draw_calls_passed: drawCallsPass,
        triangles: triangles,
        triangle_budget: this.triangleBudget,
        triangles_passed: trianglesPass,
        geometries_in_vram: geometries,
        textures_in_vram: textures,
      },
      overall_status: (fpsPass && drawCallsPass && trianglesPass) ? 'PASS' : 'OPTIMIZATION_REQUIRED',
      generated_at: new Date().toISOString(),
    };
  }

  renderTelemetry() {
    if (!this.ctx || !this.visible) return;

    const { ctx, canvas, texture, renderer } = this;
    const info = renderer?.info || { render: { calls: 0, triangles: 0 } };
    const calls = info.render.calls || 0;
    const triangles = info.render.triangles || 0;

    ctx.fillStyle = 'rgba(15, 23, 42, 0.92)';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 2;
    ctx.strokeRect(2, 2, canvas.width - 4, canvas.height - 4);

    // Header badge
    ctx.fillStyle = '#94a3b8';
    ctx.font = 'bold 11px monospace';
    ctx.fillText('META QUEST 3 / 3S PROFILER', 12, 20);

    // Dynamic FPS coloring (green >= 70, amber 55-69, red < 55)
    ctx.fillStyle = this.fps >= 70 ? '#22c55e' : this.fps >= 55 ? '#facc15' : '#ef4444';
    ctx.font = 'bold 22px monospace';
    ctx.fillText(`${this.fps} FPS`, 12, 50);

    ctx.fillStyle = '#cbd5e1';
    ctx.font = '13px monospace';
    ctx.fillText(`${this.frameTimeMs} ms (${this.targetRefreshRate}Hz)`, 124, 50);

    // Draw Calls
    const callsColor = calls <= this.drawCallBudget ? '#38bdf8' : '#ef4444';
    ctx.fillStyle = callsColor;
    ctx.font = '12px monospace';
    ctx.fillText(`Calls: ${calls} / ${this.drawCallBudget}`, 12, 80);

    // Triangles
    const triColor = triangles <= this.triangleBudget ? '#e2e8f0' : '#ef4444';
    ctx.fillStyle = triColor;
    ctx.fillText(`Tris:  ${(triangles / 1000).toFixed(1)}k / ${(this.triangleBudget / 1000)}k`, 12, 102);

    // 1% Low FPS and Stale rate
    const p1Low = this.getP1LowFps();
    ctx.fillStyle = '#94a3b8';
    ctx.font = '11px monospace';
    ctx.fillText(`1% Low: ${p1Low} FPS | Stale: ${this.staleFrames}`, 12, 124);

    if (texture) {
      texture.needsUpdate = true;
    }
  }
}
