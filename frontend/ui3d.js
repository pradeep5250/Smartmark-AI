/**
 * SmartMarks AI — Ultimate 3D Visuals & Glossy Micro-Interactions
 * 1. Three.js 3D Torus-Knot + Glass Rings + Particle Constellation on Login
 * 2. Ambient 3D Floating Geometric Depth Canvas behind all Dashboard pages
 * 3. Specular Spotlight Glare + 3D Perspective Tilt on .tilt-card elements
 * 4. Multi-Ring 3D Acoustic Plasma Orb for Gemini 4 Live Voice
 */

(function () {
  const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // 1. 3D Perspective Tilt + Specular Glare Spotlight
  function initTiltCards() {
    if (prefersReduced) return;
    document.querySelectorAll('.tilt-card').forEach((card) => {
      if (card.dataset.tiltBound) return;
      card.dataset.tiltBound = '1';
      card.addEventListener('mousemove', (e) => {
        const rect = card.getBoundingClientRect();
        const xPct = ((e.clientX - rect.left) / rect.width) * 100;
        const yPct = ((e.clientY - rect.top) / rect.height) * 100;
        const x = xPct / 100 - 0.5;
        const y = yPct / 100 - 0.5;
        card.style.setProperty('--mx', `${xPct.toFixed(1)}%`);
        card.style.setProperty('--my', `${yPct.toFixed(1)}%`);
        card.style.transform = `perspective(1100px) rotateX(${(-y * 6.5).toFixed(2)}deg) rotateY(${(x * 6.5).toFixed(2)}deg) translateY(-3px) scale3d(1.012, 1.012, 1.012)`;
      });
      card.addEventListener('mouseleave', () => {
        card.style.transform = 'perspective(1100px) rotateX(0deg) rotateY(0deg) translateY(0px) scale3d(1, 1, 1)';
      });
    });
  }

  // 2. Three.js Hero 3D Sculpture on Login Pages
  function initLogin3D() {
    const canvas = document.getElementById('login-3d-canvas');
    if (!canvas || typeof THREE === 'undefined' || prefersReduced) return;

    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, canvas.clientWidth / Math.max(canvas.clientHeight, 1), 0.1, 100);
    camera.position.z = 6.8;

    const resize = () => {
      const w = canvas.clientWidth || 640;
      const h = canvas.clientHeight || 640;
      renderer.setSize(w, h, false);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    resize();
    window.addEventListener('resize', resize);

    const group = new THREE.Group();
    scene.add(group);

    // Core 3D wireframe icosahedron
    const ico = new THREE.Mesh(
      new THREE.IcosahedronGeometry(1.75, 1),
      new THREE.MeshBasicMaterial({ color: 0x3b82f6, wireframe: true, transparent: true, opacity: 0.36 })
    );
    group.add(ico);

    // Inner glowing torus knot
    const knot = new THREE.Mesh(
      new THREE.TorusKnotGeometry(0.85, 0.24, 96, 16),
      new THREE.MeshBasicMaterial({ color: 0x10b981, wireframe: true, transparent: true, opacity: 0.42 })
    );
    group.add(knot);

    // Orbital gyroscopic rings
    const ring1 = new THREE.Mesh(
      new THREE.TorusGeometry(2.45, 0.025, 16, 100),
      new THREE.MeshBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.55 })
    );
    ring1.rotation.x = Math.PI / 3;
    group.add(ring1);

    const ring2 = new THREE.Mesh(
      new THREE.TorusGeometry(2.85, 0.02, 16, 100),
      new THREE.MeshBasicMaterial({ color: 0xa78bfa, transparent: true, opacity: 0.45 })
    );
    ring2.rotation.y = Math.PI / 4;
    group.add(ring2);

    // Starfield particles
    const ptsGeo = new THREE.BufferGeometry();
    const count = 140;
    const pos = new Float32Array(count * 3);
    for (let i = 0; i < count * 3; i++) pos[i] = (Math.random() - 0.5) * 9.5;
    ptsGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const points = new THREE.Points(
      ptsGeo,
      new THREE.PointsMaterial({ color: 0x93c5fd, size: 0.055, transparent: true, opacity: 0.85 })
    );
    scene.add(points);

    let mouseX = 0;
    let mouseY = 0;
    window.addEventListener('mousemove', (e) => {
      mouseX = (e.clientX / window.innerWidth - 0.5) * 0.75;
      mouseY = (e.clientY / window.innerHeight - 0.5) * 0.75;
    });

    function animate() {
      requestAnimationFrame(animate);
      ico.rotation.y += 0.003;
      ico.rotation.x += 0.0015;
      knot.rotation.y -= 0.0045;
      knot.rotation.z += 0.003;
      ring1.rotation.z += 0.004;
      ring2.rotation.x -= 0.0035;
      points.rotation.y += 0.001;
      group.rotation.y += (mouseX - group.rotation.y) * 0.05;
      group.rotation.x += (mouseY - group.rotation.x) * 0.05;
      renderer.render(scene, camera);
    }
    animate();
  }

  // 3. Ambient 3D Floating Depth Canvas behind Dashboards
  function initAmbientDashboard3D() {
    if (document.getElementById('login-3d-canvas') || typeof THREE === 'undefined' || prefersReduced) return;
    let canvas = document.getElementById('ambient-3d-canvas');
    if (!canvas) {
      canvas = document.createElement('canvas');
      canvas.id = 'ambient-3d-canvas';
      document.body.prepend(canvas);
    }

    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, window.innerWidth / Math.max(window.innerHeight, 1), 0.1, 100);
    camera.position.z = 8;

    const resize = () => {
      renderer.setSize(window.innerWidth, window.innerHeight, false);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      camera.aspect = window.innerWidth / Math.max(window.innerHeight, 1);
      camera.updateProjectionMatrix();
    };
    resize();
    window.addEventListener('resize', resize);

    const shapes = [];
    const geos = [
      new THREE.OctahedronGeometry(0.45, 0),
      new THREE.IcosahedronGeometry(0.52, 0),
      new THREE.TorusGeometry(0.42, 0.11, 12, 32),
    ];
    const palette = [0x3b82f6, 0x10b981, 0x8b5cf6, 0xf59e0b];

    for (let i = 0; i < 14; i++) {
      const mesh = new THREE.Mesh(
        geos[i % geos.length],
        new THREE.MeshBasicMaterial({
          color: palette[i % palette.length],
          wireframe: true,
          transparent: true,
          opacity: 0.16,
        })
      );
      mesh.position.set(
        (Math.random() - 0.5) * 14,
        (Math.random() - 0.5) * 8,
        (Math.random() - 0.5) * 4 - 1
      );
      mesh.userData = {
        vx: (Math.random() - 0.5) * 0.004,
        vy: (Math.random() - 0.5) * 0.004,
        rx: (Math.random() - 0.5) * 0.008,
        ry: (Math.random() - 0.5) * 0.008,
      };
      scene.add(mesh);
      shapes.push(mesh);
    }

    let mouseX = 0;
    let mouseY = 0;
    window.addEventListener('mousemove', (e) => {
      mouseX = (e.clientX / window.innerWidth - 0.5) * 0.4;
      mouseY = (e.clientY / window.innerHeight - 0.5) * 0.4;
    });

    function animate() {
      requestAnimationFrame(animate);
      for (const m of shapes) {
        m.rotation.x += m.userData.rx;
        m.rotation.y += m.userData.ry;
        m.position.x += m.userData.vx;
        m.position.y += m.userData.vy;
        if (Math.abs(m.position.x) > 7.5) m.userData.vx *= -1;
        if (Math.abs(m.position.y) > 4.5) m.userData.vy *= -1;
      }
      camera.position.x += (mouseX - camera.position.x) * 0.03;
      camera.position.y += (-mouseY - camera.position.y) * 0.03;
      renderer.render(scene, camera);
    }
    animate();
  }

  // 4. Multi-Ring 3D Acoustic Plasma Orb for Live Voice
  let orbActive = false;
  let orbEnergy = 0;
  function initVoiceOrb() {
    const canvas = document.getElementById('voice-orb-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let phase = 0;

    function draw() {
      const w = canvas.width = 44;
      const h = canvas.height = 44;
      ctx.clearRect(0, 0, w, h);

      const cx = w / 2;
      const cy = h / 2;
      const baseR = orbActive ? 14 + Math.sin(phase * 2.2) * 2.2 + orbEnergy * 3.5 : 12;

      // Outer aura ring
      if (orbActive) {
        ctx.beginPath();
        ctx.arc(cx, cy, baseR + 5, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(16, 185, 129, 0.45)';
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      const grad = ctx.createRadialGradient(cx - 5, cy - 5, 2, cx, cy, baseR + 4);
      if (orbActive) {
        grad.addColorStop(0, '#6ee7b7');
        grad.addColorStop(0.45, '#3b82f6');
        grad.addColorStop(0.8, '#7c3aed');
        grad.addColorStop(1, '#1e1b4b');
      } else {
        grad.addColorStop(0, '#cbd5e1');
        grad.addColorStop(0.6, '#475569');
        grad.addColorStop(1, '#1e293b');
      }

      ctx.beginPath();
      for (let a = 0; a <= Math.PI * 2; a += 0.18) {
        const wobble = orbActive ? Math.sin(a * 4 + phase * 3.4) * (1.8 + orbEnergy * 2.2) : 0;
        const r = baseR + wobble;
        const x = cx + Math.cos(a) * r;
        const y = cy + Math.sin(a) * r;
        if (a === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      phase += orbActive ? 0.09 : 0.025;
      orbEnergy *= 0.9;
      requestAnimationFrame(draw);
    }
    draw();
  }

  window.SmartMarks3D = {
    refreshTilts: initTiltCards,
    setVoiceOrbState(active, energy = 0.5) {
      orbActive = active;
      if (active) orbEnergy = Math.min(Math.max(energy, 0.2), 1.5);
    },
  };

  document.addEventListener('DOMContentLoaded', () => {
    initTiltCards();
    initLogin3D();
    initAmbientDashboard3D();
    initVoiceOrb();
  });
})();
