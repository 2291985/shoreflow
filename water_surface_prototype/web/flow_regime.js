'use strict';

const FlowRegime = (() => {
  const classes = ['mainstream', 'recirculation', 'vortex', 'stagnant'];
  const label = {
    mainstream: '平顺主流', recirculation: '岸边回流',
    vortex: '局部漩涡', stagnant: '缓滞静水',
  };
  const key = (row, column) => row + ',' + column;

  function median(values) {
    if (!values.length) return null;
    const sorted = values.slice().sort((a, b) => a - b);
    return (sorted[sorted.length >> 1] + sorted[(sorted.length - 1) >> 1]) / 2;
  }
  function physicalVector(v) {
    return [v.x_m, v.y_m, v.vx, v.vy].every(Number.isFinite);
  }
  function indexed(v) {
    return physicalVector(v) && Number.isInteger(v.row) && Number.isInteger(v.column);
  }
  function gridMap(vectors) {
    return new Map(vectors.filter(indexed).map(v => [key(v.row, v.column), v]));
  }
  function derivative(a, b, axis, spacingM) {
    if (!a || !b) return null;
    const distance = axis === 'x_m' ? b.x_m - a.x_m : b.y_m - a.y_m;
    if (!(distance > 0)) return null;
    if (spacingM > 0) {
      const slots = axis === 'x_m' ? b.column - a.column : b.row - a.row;
      if (Math.abs(distance - slots * spacingM) > spacingM * 1e-4) return null;
    }
    return [(b.vx - a.vx) / distance, (b.vy - a.vy) / distance, distance];
  }
  function temporalIntensity(vectors, history, meanSpeed) {
    const frames = history.map(gridMap);
    const amplitudes = [];
    for (const v of vectors.filter(indexed)) {
      const samples = [v];
      for (const frame of frames) {
        const prior = frame.get(key(v.row, v.column));
        // A reused integer index is meaningful only on the same physical grid.
        if (prior && Math.abs(prior.x_m - v.x_m) < 1e-7 && Math.abs(prior.y_m - v.y_m) < 1e-7) samples.push(prior);
      }
      if (samples.length < 3) continue;
      const u = samples.reduce((sum, p) => sum + p.vx, 0) / samples.length;
      const w = samples.reduce((sum, p) => sum + p.vy, 0) / samples.length;
      amplitudes.push(Math.sqrt(samples.reduce((sum, p) => sum + (p.vx - u) ** 2 + (p.vy - w) ** 2, 0) / samples.length));
    }
    return amplitudes.length ? median(amplitudes) / Math.max(meanSpeed, 0.05) : null;
  }
  function hydraulic(waterDepthM, speedMS) {
    const depth = Number.isFinite(waterDepthM) && waterDepthM > 0 ? waterDepthM : null;
    const fr = depth !== null && Number.isFinite(speedMS) && speedMS >= 0 ? speedMS / Math.sqrt(9.81 * depth) : null;
    return {
      water_depth_m: depth,
      froude_number: fr,
      hydraulic_regime: fr === null ? null : fr < 0.9 - 1e-12 ? 'subcritical' : fr > 1.1 + 1e-12 ? 'supercritical' : 'critical',
    };
  }
  function analyze(vectors, {history = [], waterDepthM = null, speedMS = null, spacingM = null} = {}) {
    const valid = vectors.filter(physicalVector);
    const mesh = gridMap(valid);
    const speeds = valid.map(v => Math.hypot(v.vx, v.vy));
    const medianSpeed = median(speeds);
    const velocityScale = Math.max(medianSpeed, 0.1);
    let sumU = 0, sumV = 0, highU = 0, highV = 0, speedSum = 0, highSpeedSum = 0;
    valid.forEach((v, i) => {
      sumU += v.vx;
      sumV += v.vy;
      speedSum += speeds[i];
      if (speeds[i] >= medianSpeed) {
        highU += v.vx;
        highV += v.vy;
        highSpeedSum += speeds[i];
      }
    });
    const ref = Math.hypot(highU, highV);
    const fractions = Object.fromEntries(classes.map(kind => [kind, 0]));
    const divergenceFractions = {convergence: 0, divergence: 0};
    let gradientCount = 0;
    const cells = valid.map((v, i) => {
      const speed = speeds[i];
      let omega = null, divergence = null, q = null, rotation = 0;
      let spacing = spacingM;
      if (indexed(v)) {
        const left = mesh.get(key(v.row, v.column - 1)), right = mesh.get(key(v.row, v.column + 1));
        const down = mesh.get(key(v.row - 1, v.column)), up = mesh.get(key(v.row + 1, v.column));
        const dx = derivative(left || v, right || v, 'x_m', spacingM);
        const dy = derivative(down || v, up || v, 'y_m', spacingM);
        if (dx && dy) {
          const [ux, vx] = dx, [uy, vy] = dy;
          omega = vx - uy;
          divergence = ux + vy;
          q = 0.25 * (omega ** 2 - (ux - vy) ** 2 - (uy + vx) ** 2);
          spacing = spacingM || Math.min(dx[2] / (left && right ? 2 : 1), dy[2] / (down && up ? 2 : 1));
          gradientCount++;
          if (divergence * spacing / velocityScale > 0.35) divergenceFractions.divergence++;
          if (divergence * spacing / velocityScale < -0.35) divergenceFractions.convergence++;
        }
      }
      let regime = 'mainstream';
      if (speed < Math.max(0.08, 0.25 * velocityScale)) regime = 'stagnant';
      else if (q > 0 && Math.abs(omega) * spacing / velocityScale > 0.35) {
        regime = 'vortex';
        rotation = Math.sign(omega);
      } else if (ref > 1e-9 * highSpeedSum && (v.vx * highU + v.vy * highV) / ref < -0.20 * speed) {
        regime = 'recirculation';
      }
      fractions[regime]++;
      return {
        row: v.row ?? null, column: v.column ?? null, regime,
        x_m: v.x_m, y_m: v.y_m, x: v.x ?? null, y: v.y ?? null,
        vorticity_s_inv: omega, divergence_s_inv: divergence, q_rot_s_inv2: q, rotation,
      };
    });
    const vortexCount = fractions.vortex;
    for (const kind of classes) fractions[kind] /= valid.length || 1;
    for (const kind of Object.keys(divergenceFractions)) divergenceFractions[kind] /= gradientCount || 1;
    const consistency = speedSum ? Math.min(1, Math.hypot(sumU, sumV) / speedSum) : null;
    const intensity = temporalIntensity(valid, history, speedSum / (valid.length || 1));
    let dominant = null;
    if (valid.length) {
      dominant = fractions.stagnant >= 0.5 ? 'stagnant' : fractions.vortex >= 0.10 ? 'vortex' : fractions.recirculation >= 0.15 ? 'recirculation' : 'mainstream';
    }
    const title = dominant === 'mainstream' && (intensity >= 0.2 || (consistency !== null && consistency < 0.8)) ? '强紊动主流' : label[dominant] ?? null;
    return {
      cells, fractions, dominant_regime: dominant, label: title,
      turbulence_intensity: intensity, direction_consistency: consistency, vortex_count: vortexCount,
      divergence_fractions: divergenceFractions, ...hydraulic(waterDepthM, valid.length ? speedMS : null),
    };
  }

  return {analyze, hydraulic};
})();
function analyzeFlowRegime(vectors, options) {
  return FlowRegime.analyze(vectors, options);
}
if (typeof module !== 'undefined' && module.exports) module.exports = FlowRegime;
