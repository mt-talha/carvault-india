"use client";

import React, { useEffect, useRef } from "react";

export type AutoOrbShape =
  | "car"
  | "wheel"
  | "gearbox"
  | "steering"
  | "gauge"
  | "piston"
  | "road"
  | "key";

export const AUTO_ORB_SHAPES: Array<{ id: AutoOrbShape; label: string }> = [
  { id: "car", label: "Car Profile" },
  { id: "wheel", label: "Alloy Wheel" },
  { id: "gearbox", label: "6-Speed Gate" },
  { id: "steering", label: "Sport Steering" },
  { id: "gauge", label: "Speedometer" },
  { id: "piston", label: "Twin Pistons" },
  { id: "road", label: "Open Highway" },
  { id: "key", label: "Smart Key" },
];

const TOTAL_DOTS = 160;

interface TargetDot {
  x: number;
  y: number;
  r: number;
  shade: number; // 0 = full ink, 1 = faded
}

interface LiveParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  r: number;
  shade: number;
}

export interface AutoMorphOrbProps {
  shape: AutoOrbShape;
  size?: number;
  theme?: "light" | "dark";
  color?: string;
  speed?: number;
  paused?: boolean;
  onClick?: () => void;
  className?: string;
  style?: React.CSSProperties;
  "aria-label"?: string;
}

function frac(x: number): number {
  return x - Math.floor(x);
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function smoothstep(t: number): number {
  const c = Math.max(0, Math.min(1, t));
  return c * c * (3 - 2 * c);
}

function parseHexColor(hex: string): [number, number, number] {
  const clean = hex.trim().replace("#", "");
  if (clean.length === 3) {
    return [
      parseInt(clean[0] + clean[0], 16) || 17,
      parseInt(clean[1] + clean[1], 16) || 19,
      parseInt(clean[2] + clean[2], 16) || 21,
    ];
  }
  if (clean.length === 6) {
    return [
      parseInt(clean.slice(0, 2), 16) || 17,
      parseInt(clean.slice(2, 4), 16) || 19,
      parseInt(clean.slice(4, 6), 16) || 21,
    ];
  }
  return [17, 19, 21];
}

function samplePolyline(
  pts: Array<[number, number]>,
  count: number,
  r = 1,
  shade = 0
): TargetDot[] {
  if (pts.length < 2 || count <= 0) return [];
  const segLengths: number[] = [];
  let total = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const dx = pts[i + 1][0] - pts[i][0];
    const dy = pts[i + 1][1] - pts[i][1];
    const len = Math.hypot(dx, dy);
    segLengths.push(len);
    total += len;
  }
  if (total === 0) return [];

  const out: TargetDot[] = [];
  for (let k = 0; k < count; k++) {
    const targetDist = count === 1 ? 0 : (k / (count - 1)) * total;
    let acc = 0;
    let segIdx = 0;
    while (segIdx < segLengths.length - 1 && acc + segLengths[segIdx] < targetDist) {
      acc += segLengths[segIdx];
      segIdx++;
    }
    const segLen = segLengths[segIdx] || 1;
    const localT = Math.max(0, Math.min(1, (targetDist - acc) / segLen));
    const [x0, y0] = pts[segIdx];
    const [x1, y1] = pts[segIdx + 1];
    out.push({
      x: lerp(x0, x1, localT),
      y: lerp(y0, y1, localT),
      r,
      shade,
    });
  }
  return out;
}

function sampleArc(
  cx: number,
  cy: number,
  radius: number,
  startAngle: number,
  endAngle: number,
  count: number,
  r = 1,
  shade = 0,
  closed = false
): TargetDot[] {
  const out: TargetDot[] = [];
  for (let i = 0; i < count; i++) {
    const f = closed ? i / count : count === 1 ? 0 : i / (count - 1);
    const a = lerp(startAngle, endAngle, f);
    out.push({
      x: cx + Math.cos(a) * radius,
      y: cy + Math.sin(a) * radius,
      r,
      shade,
    });
  }
  return out;
}

function rotateDot(dot: TargetDot, angle: number): TargetDot {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  return {
    ...dot,
    x: dot.x * c - dot.y * s,
    y: dot.x * s + dot.y * c,
  };
}

function normalizeCount(dots: TargetDot[]): TargetDot[] {
  if (dots.length === TOTAL_DOTS) return dots;
  if (dots.length > TOTAL_DOTS) return dots.slice(0, TOTAL_DOTS);
  const padded = [...dots];
  let idx = 0;
  while (padded.length < TOTAL_DOTS && dots.length > 0) {
    padded.push({ ...dots[idx % dots.length], r: dots[idx % dots.length].r * 0.85 });
    idx++;
  }
  return padded;
}

function buildCarDots(t: number): TargetDot[] {
  const bob = Math.sin(t * 3.4) * 0.014;
  const dots: TargetDot[] = [];

  // Main fastback / SUV silhouette moving right
  const body = samplePolyline(
    [
      [-0.84, 0.2 + bob],
      [-0.86, 0.01 + bob],
      [-0.78, -0.06 + bob],
      [-0.44, -0.35 + bob],
      [0.09, -0.35 + bob],
      [0.44, -0.05 + bob],
      [0.83, 0.03 + bob],
      [0.88, 0.14 + bob],
      [0.83, 0.22 + bob],
    ],
    52,
    1.12,
    0.04
  );
  dots.push(...body);

  // Swept cabin glasshouse outline
  const cabin = samplePolyline(
    [
      [-0.36, -0.08 + bob],
      [-0.14, -0.26 + bob],
      [0.07, -0.26 + bob],
      [0.34, -0.08 + bob],
      [-0.36, -0.08 + bob],
    ],
    18,
    0.88,
    0.34
  );
  dots.push(...cabin);

  // Lower side sill between wheel arches
  dots.push(
    ...samplePolyline(
      [
        [-0.22, 0.22 + bob],
        [0.23, 0.22 + bob],
      ],
      6,
      1.0,
      0.15
    )
  );

  // Spinning rear & front wheels
  const wheelCenters = [-0.48, 0.48];
  const spin = t * 3.4;
  for (const wx of wheelCenters) {
    const wy = 0.24;
    // Tire ring
    dots.push(...sampleArc(wx, wy, 0.2, spin, spin + Math.PI * 2, 22, 1.05, 0.05, true));
    // 5 rotating spokes
    for (let s = 0; s < 5; s++) {
      const a = spin + (s * Math.PI * 2) / 5;
      dots.push({
        x: wx + Math.cos(a) * 0.095,
        y: wy + Math.sin(a) * 0.095,
        r: 0.88,
        shade: 0.3,
      });
      dots.push({
        x: wx + Math.cos(a) * 0.14,
        y: wy + Math.sin(a) * 0.14,
        r: 0.78,
        shade: 0.4,
      });
    }
    // Center hub + subtle caliper/cap dot
    dots.push({ x: wx, y: wy, r: 1.15, shade: 0 });
    dots.push({ x: wx, y: wy, r: 0.85, shade: 0.2 });
    // Wheel-well subtle top brow
    dots.push({ x: wx - 0.18, y: wy - 0.12 + bob, r: 0.78, shade: 0.42 });
    dots.push({ x: wx + 0.18, y: wy - 0.12 + bob, r: 0.78, shade: 0.42 });
  }

  // Scrolling road surface & aerodynamic trailing streaks
  for (let i = 0; i < 10; i++) {
    const u = frac(i / 10 - t * 0.55);
    const rx = lerp(-0.88, 0.88, u);
    const edgeFade = Math.abs(u - 0.5) * 1.4;
    dots.push({
      x: rx,
      y: 0.51,
      r: 0.82,
      shade: Math.min(0.8, 0.22 + edgeFade),
    });
  }
  for (let i = 0; i < 4; i++) {
    const u = frac(i / 4 - t * 0.85);
    dots.push({
      x: lerp(-0.96, -0.56, u),
      y: -0.14 + i * 0.07 + bob,
      r: 0.78,
      shade: 0.35 + u * 0.4,
    });
  }

  return normalizeCount(dots);
}

function buildWheelDots(t: number): TargetDot[] {
  const rot = t * 1.15;
  const dots: TargetDot[] = [];

  // Outer tire sidewall
  dots.push(...sampleArc(0, 0, 0.85, rot, rot + Math.PI * 2, 54, 1.14, 0.04, true));
  // Inner alloy rim barrel
  dots.push(...sampleArc(0, 0, 0.62, -rot * 0.3, -rot * 0.3 + Math.PI * 2, 34, 0.96, 0.24, true));

  // 5 twin-blade rotating alloy spokes
  for (let s = 0; s < 5; s++) {
    const baseAngle = rot + (s * Math.PI * 2) / 5;
    const perp = baseAngle + Math.PI / 2;
    for (let k = 0; k < 5; k++) {
      const f = k / 4;
      const dist = lerp(0.19, 0.58, f);
      const spread = lerp(0.032, 0.055, f);
      const cx = Math.cos(baseAngle) * dist;
      const cy = Math.sin(baseAngle) * dist;
      dots.push({
        x: cx + Math.cos(perp) * spread,
        y: cy + Math.sin(perp) * spread,
        r: 1.04,
        shade: 0.05,
      });
      dots.push({
        x: cx - Math.cos(perp) * spread,
        y: cy - Math.sin(perp) * spread,
        r: 1.04,
        shade: 0.05,
      });
    }
  }

  // Center hub ring + 5 lug nuts + center cap
  dots.push(...sampleArc(0, 0, 0.16, rot, rot + Math.PI * 2, 12, 0.95, 0.2, true));
  for (let l = 0; l < 5; l++) {
    const a = rot + (l * Math.PI * 2) / 5 + Math.PI / 5;
    dots.push({ x: Math.cos(a) * 0.09, y: Math.sin(a) * 0.09, r: 1.1, shade: 0 });
  }
  dots.push({ x: 0, y: 0, r: 1.28, shade: 0 });
  dots.push(...sampleArc(0, 0, 0.74, 0, Math.PI * 2, 4, 0.72, 0.55, true));

  return normalizeCount(dots);
}

const GEAR_PATH: Array<[number, number]> = [
  [-0.36, -0.45], // 1st
  [-0.36, 0.0],
  [-0.36, 0.45],  // 2nd
  [-0.36, 0.0],
  [0.0, 0.0],
  [0.0, -0.45],   // 3rd
  [0.0, 0.0],
  [0.0, 0.45],    // 4th
  [0.0, 0.0],
  [0.36, 0.0],
  [0.36, -0.45],  // 5th
  [0.36, 0.0],
  [0.0, 0.0],
  [-0.36, 0.0],
  [-0.36, -0.45], // back to 1st
];

function getShifterKnobPos(t: number): [number, number] {
  const segCount = GEAR_PATH.length - 1;
  const u = frac(t * 0.14) * segCount;
  const idx = Math.floor(u) % segCount;
  const local = smoothstep(u - Math.floor(u));
  const p0 = GEAR_PATH[idx];
  const p1 = GEAR_PATH[idx + 1];
  return [lerp(p0[0], p1[0], local), lerp(p0[1], p1[1], local)];
}

function buildGearboxDots(t: number): TargetDot[] {
  const dots: TargetDot[] = [];

  // Circular shift-boot bezel
  dots.push(...sampleArc(0, 0, 0.85, 0, Math.PI * 2, 44, 0.88, 0.42, true));

  // H-Pattern 6-speed gate rails
  dots.push(...samplePolyline([[-0.36, -0.46], [-0.36, 0.46]], 18, 0.96, 0.25));
  dots.push(...samplePolyline([[0.0, -0.46], [0.0, 0.46]], 18, 0.96, 0.25));
  dots.push(...samplePolyline([[0.36, -0.46], [0.36, 0.46]], 18, 0.96, 0.25));
  dots.push(...samplePolyline([[-0.36, 0.0], [0.36, 0.0]], 18, 0.96, 0.25));

  // Animated shift knob gliding along the gate channels
  const [kx, ky] = getShifterKnobPos(t);
  dots.push(...sampleArc(kx, ky, 0.165, 0, Math.PI * 2, 24, 1.24, 0, true));
  dots.push(...sampleArc(kx, ky, 0.085, 0, Math.PI * 2, 14, 1.15, 0.08, true));
  for (let i = 0; i < 6; i++) {
    const a = (i * Math.PI * 2) / 6;
    dots.push({ x: kx + Math.cos(a) * 0.03, y: ky + Math.sin(a) * 0.03, r: 1.1, shade: 0 });
  }

  return normalizeCount(dots);
}

function buildSteeringDots(t: number): TargetDot[] {
  const steer = Math.sin(t * 1.1) * 0.52 + Math.sin(t * 2.2) * 0.07;
  const dots: TargetDot[] = [];

  // Double-ring wheel rim for tactile thickness
  dots.push(...sampleArc(0, 0, 0.84, 0, Math.PI * 2, 52, 1.12, 0.04, true));
  dots.push(...sampleArc(0, 0, 0.69, 0, Math.PI * 2, 40, 0.94, 0.22, true));

  // 3 sport spokes (left, right, and bottom twin-feel)
  const spokeAngles = [Math.PI - 0.16, 0.16, Math.PI / 2];
  for (const ang of spokeAngles) {
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);
    const px = -sa;
    const py = ca;
    for (let k = 0; k < 7; k++) {
      const dist = lerp(0.26, 0.66, k / 6);
      const halfW = lerp(0.065, 0.04, k / 6);
      dots.push({ x: ca * dist + px * halfW, y: sa * dist + py * halfW, r: 1.0, shade: 0.1 });
      dots.push({ x: ca * dist - px * halfW, y: sa * dist - py * halfW, r: 1.0, shade: 0.1 });
    }
  }

  // Center airbag hub + emblem + 12-o'clock top marker
  dots.push(...sampleArc(0, 0, 0.23, 0, Math.PI * 2, 18, 1.06, 0.08, true));
  dots.push(...sampleArc(0, 0, 0.09, 0, Math.PI * 2, 6, 1.12, 0, true));
  dots.push({ x: 0, y: -0.765, r: 1.32, shade: 0 });
  dots.push({ x: 0, y: -0.765, r: 1.15, shade: 0 });

  return normalizeCount(dots.map((d) => rotateDot(d, steer)));
}

function buildGaugeDots(t: number): TargetDot[] {
  const dots: TargetDot[] = [];
  const startA = Math.PI * 0.75; // 135 deg
  const endA = Math.PI * 2.25;   // 405 deg

  // 270-deg outer dial bezel
  dots.push(...sampleArc(0, 0.04, 0.85, startA, endA, 56, 1.04, 0.12));

  // 11 radial speed/RPM tick marks
  for (let i = 0; i <= 10; i++) {
    const a = lerp(startA, endA, i / 10);
    const isRedline = i >= 8;
    for (let j = 0; j < 3; j++) {
      const rad = lerp(0.61, 0.74, j / 2);
      dots.push({
        x: Math.cos(a) * rad,
        y: 0.04 + Math.sin(a) * rad,
        r: isRedline ? 1.15 : 0.92,
        shade: isRedline ? 0 : 0.3,
      });
    }
  }

  // Sweeping needle angle
  const rev = 0.5 + 0.35 * Math.sin(t * 1.35) + 0.13 * Math.sin(t * 2.85);
  const needleA = lerp(startA + 0.15, endA - 0.12, Math.max(0, Math.min(1, rev)));

  // Active illuminated inner sweep arc up to needle
  dots.push(...sampleArc(0, 0.04, 0.49, startA, needleA, 24, 0.9, 0.25));

  // Tapered needle from counterweight (-0.14) to tip (0.67)
  for (let i = 0; i < 32; i++) {
    const f = i / 31;
    const dist = lerp(-0.14, 0.67, f);
    dots.push({
      x: Math.cos(needleA) * dist,
      y: 0.04 + Math.sin(needleA) * dist,
      r: lerp(1.22, 0.82, f),
      shade: 0,
    });
  }

  // Center pivot cap
  dots.push(...sampleArc(0, 0.04, 0.12, 0, Math.PI * 2, 12, 1.15, 0, true));
  dots.push({ x: 0, y: 0.04, r: 1.3, shade: 0 });
  dots.push({ x: 0, y: 0.04, r: 1.0, shade: 0 });
  dots.push({ x: 0, y: 0.04, r: 0.8, shade: 0.2 });

  return normalizeCount(dots);
}

function buildKeyDots(t: number): TargetDot[] {
  const dots: TargetDot[] = [];
  const bob = Math.sin(t * 2.0) * 0.025;

  // Key bow (rounded head) at (-0.34, 0)
  dots.push(...sampleArc(-0.34, 0, 0.32, 0, Math.PI * 2, 46, 1.12, 0.04, true));
  // Keyring cutout inside bow
  dots.push(...sampleArc(-0.42, 0, 0.11, 0, Math.PI * 2, 18, 0.92, 0.22, true));

  // Key blade spine + bitted teeth extending right
  const blade = samplePolyline(
    [
      [-0.03, -0.075],
      [0.74, -0.075],
      [0.82, 0.0],
      [0.74, 0.12],
      [0.62, 0.12],
      [0.58, 0.04],
      [0.48, 0.04],
      [0.44, 0.14],
      [0.31, 0.14],
      [0.27, 0.04],
      [0.16, 0.04],
      [0.12, 0.12],
      [-0.03, 0.12],
    ],
    52,
    1.05,
    0.05
  );
  dots.push(...blade);

  // Expanding wireless unlock signal arcs radiating from the key bow
  for (let wave = 0; wave < 2; wave++) {
    const phase = frac(t * 0.65 + wave * 0.5);
    const waveRadius = lerp(0.45, 0.84, phase);
    const waveFade = Math.min(0.88, 0.15 + phase * 0.72);
    dots.push(
      ...sampleArc(
        -0.34,
        0,
        waveRadius,
        Math.PI * 0.68,
        Math.PI * 1.32,
        22,
        lerp(1.05, 0.75, phase),
        waveFade
      )
    );
  }

  // Tilt the entire key -32 deg and apply subtle vertical float
  const tilted = dots.map((d) => {
    const rot = rotateDot(d, -0.56);
    return { ...rot, y: rot.y + bob };
  });

  return normalizeCount(tilted);
}

function buildPistonDots(t: number): TargetDot[] {
  const dots: TargetDot[] = [];
  const crankA = t * 3.4;

  // Two opposing vertical cylinders
  const cylinders: Array<{ cx: number; phase: number }> = [
    { cx: -0.36, phase: 0 },
    { cx: 0.36, phase: Math.PI },
  ];

  for (const cyl of cylinders) {
    // Cylinder sleeve walls
    dots.push(...samplePolyline([[cyl.cx - 0.21, -0.72], [cyl.cx - 0.21, 0.14]], 11, 0.86, 0.42));
    dots.push(...samplePolyline([[cyl.cx + 0.21, -0.72], [cyl.cx + 0.21, 0.14]], 11, 0.86, 0.42));

    // Reciprocating piston crown + compression rings
    const theta = crankA + cyl.phase;
    const py = -0.3 + Math.sin(theta) * 0.2;
    dots.push(
      ...samplePolyline(
        [
          [cyl.cx - 0.14, py - 0.12],
          [cyl.cx + 0.14, py - 0.12],
          [cyl.cx + 0.14, py + 0.08],
          [cyl.cx - 0.14, py + 0.08],
          [cyl.cx - 0.14, py - 0.12],
        ],
        22,
        1.1,
        0.03
      )
    );
    // Compression ring stripe
    dots.push(
      ...samplePolyline(
        [
          [cyl.cx - 0.12, py - 0.03],
          [cyl.cx + 0.12, py - 0.03],
        ],
        5,
        0.95,
        0.22
      )
    );

    // Connecting rod down to crankpin
    const pinX = cyl.cx * 0.45 + Math.cos(theta) * 0.16;
    const pinY = 0.54 + Math.sin(theta) * 0.16;
    dots.push(...samplePolyline([[cyl.cx, py + 0.08], [pinX, pinY]], 12, 1.0, 0.15));
    dots.push({ x: pinX, y: pinY, r: 1.25, shade: 0 });
  }

  // Lower rotating crankshaft flywheel
  dots.push(...sampleArc(0, 0.54, 0.3, crankA, crankA + Math.PI * 2, 28, 1.0, 0.22, true));
  dots.push(...sampleArc(0, 0.54, 0.09, 0, Math.PI * 2, 8, 1.15, 0, true));

  return normalizeCount(dots);
}

function buildRoadDots(t: number): TargetDot[] {
  const dots: TargetDot[] = [];
  const sway = Math.sin(t * 1.15) * 0.2;

  // Horizon arc frame
  dots.push(...sampleArc(0, 0, 0.86, Math.PI * 1.1, Math.PI * 1.9, 32, 0.85, 0.42));

  // Left & right winding perspective highway edges
  const leftRoad: Array<[number, number]> = [];
  const rightRoad: Array<[number, number]> = [];
  const steps = 16;
  for (let i = 0; i <= steps; i++) {
    const f = i / steps; // 0 = foreground bottom, 1 = horizon
    const y = lerp(0.76, -0.42, f);
    const halfW = lerp(0.76, 0.075, Math.pow(f, 0.78));
    const centerX = sway * Math.pow(f, 1.5) - sway * 0.25 * Math.sin(f * Math.PI);
    leftRoad.push([centerX - halfW, y]);
    rightRoad.push([centerX + halfW, y]);
  }
  dots.push(...samplePolyline(leftRoad, 46, 1.12, 0.05));
  dots.push(...samplePolyline(rightRoad, 46, 1.12, 0.05));

  // Perspective center lane dashes rushing forward toward the viewer
  const dashCount = 6;
  for (let d = 0; d < dashCount; d++) {
    const fBase = frac(d / dashCount - t * 0.55);
    for (let k = 0; k < 4; k++) {
      const f = Math.min(0.98, fBase + k * 0.028);
      const y = lerp(0.74, -0.4, f);
      const centerX = sway * Math.pow(f, 1.5) - sway * 0.25 * Math.sin(f * Math.PI);
      const perspectiveScale = lerp(1.25, 0.68, f);
      dots.push({
        x: centerX,
        y,
        r: perspectiveScale,
        shade: f * 0.45,
      });
    }
  }

  // Subtle horizon sun/destination crest
  dots.push(...sampleArc(sway, -0.52, 0.11, 0, Math.PI * 2, 12, 0.95, 0.18, true));

  return normalizeCount(dots);
}

function getShapeDots(shape: AutoOrbShape, t: number): TargetDot[] {
  switch (shape) {
    case "car":
      return buildCarDots(t);
    case "wheel":
      return buildWheelDots(t);
    case "gearbox":
      return buildGearboxDots(t);
    case "steering":
      return buildSteeringDots(t);
    case "gauge":
      return buildGaugeDots(t);
    case "piston":
      return buildPistonDots(t);
    case "road":
      return buildRoadDots(t);
    case "key":
      return buildKeyDots(t);
  }
}

export function AutoMorphOrb({
  shape,
  size = 104,
  theme = "light",
  color,
  speed = 1,
  paused = false,
  onClick,
  className,
  style,
  "aria-label": ariaLabel,
}: AutoMorphOrbProps) {
  const resolvedColor = color ?? (theme === "dark" ? "#f7f5f0" : "#111315");
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const shapeRef = useRef<AutoOrbShape>(shape);
  const themeRef = useRef<"light" | "dark">(theme);
  const colorRef = useRef<string>(resolvedColor);
  const speedRef = useRef<number>(speed);
  const pausedRef = useRef<boolean>(paused);
  const particlesRef = useRef<LiveParticle[] | null>(null);
  const pointerRef = useRef<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  // Trigger a gentle kinetic ripple whenever the target shape changes
  useEffect(() => {
    if (shapeRef.current !== shape && particlesRef.current) {
      for (let i = 0; i < particlesRef.current.length; i++) {
        const p = particlesRef.current[i];
        const angle = Math.atan2(p.y, p.x) + (i % 2 === 0 ? 0.35 : -0.35);
        p.vx += Math.cos(angle) * 0.45;
        p.vy += Math.sin(angle) * 0.45;
      }
    }
    shapeRef.current = shape;
  }, [shape]);

  useEffect(() => {
    themeRef.current = theme;
    colorRef.current = resolvedColor;
  }, [theme, resolvedColor]);

  useEffect(() => {
    speedRef.current = speed;
  }, [speed]);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (!particlesRef.current) {
      const initial = getShapeDots(shapeRef.current, 0);
      particlesRef.current = initial.map((d) => ({
        x: d.x,
        y: d.y,
        vx: 0,
        vy: 0,
        r: d.r,
        shade: d.shade,
      }));
    }

    let isVisible = true;
    const io =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            (entries) => {
              isVisible = entries[0]?.isIntersecting ?? true;
            },
            { threshold: 0.05 }
          )
        : null;
    io?.observe(canvas);

    const handleVisibility = () => {
      if (document.hidden) lastTime = performance.now();
    };
    document.addEventListener("visibilitychange", handleVisibility);

    let rafId = 0;
    let elapsed = 0;
    let lastTime = performance.now();

    const drawFrame = (particles: LiveParticle[]) => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const targetPx = Math.round(size * dpr);
      if (canvas.width !== targetPx || canvas.height !== targetPx) {
        canvas.width = targetPx;
        canvas.height = targetPx;
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);

      const cx = size / 2;
      const cy = size / 2;
      const scale = size * 0.43;
      const isCompact = size <= 36;
      const step = isCompact ? 2 : 1;
      const baseDotR = isCompact
        ? Math.max(0.75, size * 0.028)
        : Math.max(0.95, size * 0.0155);
      const [cr, cg, cb] = parseHexColor(colorRef.current);
      const isDark = themeRef.current === "dark";
      const fadeR = isDark ? 17 : 255;
      const fadeG = isDark ? 19 : 253;
      const fadeB = isDark ? 21 : 248;

      for (let i = 0; i < particles.length; i += step) {
        const p = particles[i];
        const alpha = Math.max(0.14, 1 - p.shade * 0.78);
        const r = Math.round(lerp(cr, fadeR, p.shade * 0.55));
        const g = Math.round(lerp(cg, fadeG, p.shade * 0.55));
        const b = Math.round(lerp(cb, fadeB, p.shade * 0.55));

        ctx.fillStyle = `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(
          cx + p.x * scale,
          cy + p.y * scale,
          Math.max(0.65, baseDotR * p.r),
          0,
          Math.PI * 2
        );
        ctx.fill();
      }
    };

    if (reducedMotion) {
      const staticDots = getShapeDots(shapeRef.current, 0);
      particlesRef.current = staticDots.map((d) => ({
        x: d.x,
        y: d.y,
        vx: 0,
        vy: 0,
        r: d.r,
        shade: d.shade,
      }));
      drawFrame(particlesRef.current);
      return () => {
        io?.disconnect();
        document.removeEventListener("visibilitychange", handleVisibility);
      };
    }

    const step = (now: number) => {
      rafId = requestAnimationFrame(step);
      const dt = Math.min(0.04, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;

      if (!isVisible || document.hidden) return;
      if (!pausedRef.current) {
        elapsed += dt * speedRef.current;
      }

      const targets = getShapeDots(shapeRef.current, elapsed);
      const particles = particlesRef.current!;
      const ptr = pointerRef.current;

      // Frame-rate independent spring integration (sub-stepped for 60Hz/120Hz parity)
      const stiffness = 92;
      const damping = 13.5;
      const blendRate = 1 - Math.exp(-10 * dt);

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        const tgt = targets[i];

        const ax = (tgt.x - p.x) * stiffness - p.vx * damping;
        const ay = (tgt.y - p.y) * stiffness - p.vy * damping;
        p.vx += ax * dt;
        p.vy += ay * dt;

        // Subtle interactive pointer repulsion when hovering the orb
        if (ptr.active) {
          const dx = p.x - ptr.x;
          const dy = p.y - ptr.y;
          const distSq = dx * dx + dy * dy;
          if (distSq > 0.0001 && distSq < 0.24) {
            const dist = Math.sqrt(distSq);
            const push = ((0.49 - dist) / 0.49) * 14 * dt;
            p.vx += (dx / dist) * push;
            p.vy += (dy / dist) * push;
          }
        }

        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.r = lerp(p.r, tgt.r, blendRate);
        p.shade = lerp(p.shade, tgt.shade, blendRate);
      }

      drawFrame(particles);
    };

    rafId = requestAnimationFrame(step);

    return () => {
      cancelAnimationFrame(rafId);
      io?.disconnect();
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [size]);

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const scale = rect.width * 0.43;
    if (scale <= 0) return;
    pointerRef.current = {
      x: (e.clientX - rect.left - rect.width / 2) / scale,
      y: (e.clientY - rect.top - rect.height / 2) / scale,
      active: true,
    };
  };

  const handlePointerLeave = () => {
    pointerRef.current.active = false;
  };

  const activeMeta = AUTO_ORB_SHAPES.find((s) => s.id === shape);

  return (
    <canvas
      ref={canvasRef}
      role="img"
      aria-label={ariaLabel || `${activeMeta?.label ?? "Automotive"} animated emblem`}
      onClick={onClick}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      className={className}
      style={{
        width: size,
        height: size,
        display: "block",
        cursor: onClick ? "pointer" : "default",
        ...style,
      }}
    />
  );
}
