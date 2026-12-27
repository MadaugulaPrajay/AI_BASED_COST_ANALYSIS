(function () {
  "use strict";

  var canvas = null;
  var ctx = null;
  var manifest = null;
  var activeTheme = "modern_sandstone";
  var floorFilter = "all";
  var showFootings = false;
  var cutawayRoof = false;
  var autoRotate = false;
  var animRolesFilter = null;
  var animTimer = null;
  var skyColors = ["#e6f1fa", "#f7fbff"];
  var sunLight = [0.55, 0.75, 0.36];

  var cam = {
    yaw: 0.72,
    pitch: 0.48,
    zoom: 1.0,
    panX: 0,
    panY: 0
  };
  var dragging = false;
  var lastX = 0;
  var lastY = 0;

  var UNIT_CORNERS = [
    [-0.5, -0.5, 0.5],
    [0.5, -0.5, 0.5],
    [0.5, 0.5, 0.5],
    [-0.5, 0.5, 0.5],
    [-0.5, -0.5, -0.5],
    [0.5, -0.5, -0.5],
    [0.5, 0.5, -0.5],
    [-0.5, 0.5, -0.5]
  ];

  var UNIT_FACES = [
    [0, 1, 2, 3, [0, 0, 1]],
    [5, 4, 7, 6, [0, 0, -1]],
    [1, 5, 6, 2, [1, 0, 0]],
    [4, 0, 3, 7, [-1, 0, 0]],
    [3, 2, 6, 7, [0, 1, 0]],
    [4, 5, 1, 0, [0, -1, 0]]
  ];

  function shadeHex(hex, factor, alpha) {
    var clean = (hex || "#cbd5e1").replace("#", "");
    var r = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(0, 2), 16) * factor)));
    var g = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(2, 4), 16) * factor)));
    var b = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(4, 6), 16) * factor)));
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  function renderFrame() {
    if (!ctx || !canvas || !manifest) return;
    var w = canvas.width;
    var h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Subtle sky-to-drafting background gradient
    var grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, skyColors[0]);
    grad.addColorStop(1, skyColors[1]);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    var maxDim = Math.max(manifest.plot_width_m || 15, manifest.plot_length_m || 18, manifest.total_height_m || 12);
    var dist = maxDim * 2.1 / cam.zoom;
    var fov = Math.min(w, h) * 1.15;

    var cy = Math.cos(cam.yaw);
    var sy = Math.sin(cam.yaw);
    var cp = Math.cos(cam.pitch);
    var sp = Math.sin(cam.pitch);

    var targetY = (manifest.total_height_m || 9) * 0.35;
    var facesToDraw = [];

    // Light direction normalized
    var lx = sunLight[0];
    var ly = sunLight[1];
    var lz = sunLight[2];

    var maxFloorSel = floorFilter === "all" ? 9999 : parseInt(floorFilter, 10);

    for (var ei = 0; ei < manifest.elements.length; ei++) {
      var el = manifest.elements[ei];
      if (animRolesFilter && animRolesFilter.indexOf(el.role) === -1) continue;
      if (el.role === "footing" && !showFootings && !animRolesFilter) continue;
      if (el.floor_level >= 0 && el.floor_level > maxFloorSel) continue;
      if (cutawayRoof && el.role === "slab" && el.floor_level >= maxFloorSel) continue;
      if (cutawayRoof && (el.role === "parapet" || el.role === "oht") && floorFilter === "all") continue;

      var ca = Math.cos(el.angle_y || 0);
      var sa = Math.sin(el.angle_y || 0);
      var worldVerts = [];
      for (var vi = 0; vi < 8; vi++) {
        var uc = UNIT_CORNERS[vi];
        var px = uc[0] * el.sx;
        var py = uc[1] * el.sy;
        var pz = uc[2] * el.sz;
        var wx = el.x + px * ca + pz * sa;
        var wy = el.y + py - targetY;
        var wz = el.z - px * sa + pz * ca;
        worldVerts.push([wx, wy, wz]);
      }

      for (var fi = 0; fi < 6; fi++) {
        var fspec = UNIT_FACES[fi];
        var nLocal = fspec[4];
        var nwx = nLocal[0] * ca + nLocal[2] * sa;
        var nwy = nLocal[1];
        var nwz = -nLocal[0] * sa + nLocal[2] * ca;

        var camPts = [];
        var zSum = 0;
        var clipped = false;
        for (var k = 0; k < 4; k++) {
          var wv = worldVerts[fspec[k]];
          // Rotate world around Y then X
          var x1 = wv[0] * cy + wv[2] * sy;
          var z1 = -wv[0] * sy + wv[2] * cy;
          var y2 = wv[1] * cp - z1 * sp;
          var z2 = wv[1] * sp + z1 * cp + dist;
          if (z2 < 0.8) {
            clipped = true;
            break;
          }
          var sx = w * 0.5 + cam.panX + (x1 / z2) * fov;
          var syScreen = h * 0.5 + cam.panY - (y2 / z2) * fov;
          camPts.push([sx, syScreen]);
          zSum += z2;
        }
        if (clipped) continue;

        // Simple backface check in screen coordinates
        var cross = (camPts[1][0] - camPts[0][0]) * (camPts[2][1] - camPts[0][1]) -
                    (camPts[1][1] - camPts[0][1]) * (camPts[2][0] - camPts[0][0]);
        if (cross >= 0 && el.role !== "window") continue;

        var diffuse = Math.max(0.45, Math.min(1.08, 0.58 + 0.48 * Math.max(0, nwx * lx + nwy * ly + nwz * lz)));
        facesToDraw.push({
          pts: camPts,
          depth: zSum * 0.25,
          fill: shadeHex(el.color, diffuse, el.opacity || 1.0),
          stroke: el.role === "plot" ? "rgba(24,59,86,0.22)" : "rgba(15,35,60,0.26)"
        });
      }
    }

    facesToDraw.sort(function (a, b) {
      return b.depth - a.depth;
    });

    for (var i = 0; i < facesToDraw.length; i++) {
      var fd = facesToDraw[i];
      ctx.beginPath();
      ctx.moveTo(fd.pts[0][0], fd.pts[0][1]);
      ctx.lineTo(fd.pts[1][0], fd.pts[1][1]);
      ctx.lineTo(fd.pts[2][0], fd.pts[2][1]);
      ctx.lineTo(fd.pts[3][0], fd.pts[3][1]);
      ctx.closePath();
      ctx.fillStyle = fd.fill;
      ctx.fill();
      ctx.strokeStyle = fd.stroke;
      ctx.lineWidth = 0.7;
      ctx.stroke();
    }

    // HUD hint overlay
    ctx.fillStyle = "rgba(18, 42, 66, 0.72)";
    ctx.font = "12px Segoe UI, sans-serif";
    ctx.fillText("Drag: 360° Orbit · Wheel: Zoom · Floor Slice: " + (floorFilter === "all" ? "All Floors" : "Up to Floor " + floorFilter), 14, h - 14);
  }

  function fetchScene(themeName) {
    if (!canvas) return;
    var url = canvas.getAttribute("data-scene-url") + "?theme=" + encodeURIComponent(themeName);
    fetch(url, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        manifest = data;
        var glbLink = document.getElementById("btn-download-glb");
        if (glbLink) {
          var baseGlb = glbLink.getAttribute("data-base-href");
          glbLink.href = baseGlb + "?theme=" + encodeURIComponent(themeName);
        }
        renderFrame();
      })
      .catch(function () {});
  }

  function tickOrbit() {
    if (autoRotate && manifest) {
      cam.yaw += 0.012;
      renderFrame();
    }
    window.requestAnimationFrame(tickOrbit);
  }

  document.addEventListener("DOMContentLoaded", function () {
    canvas = document.getElementById("studio-3d-canvas");
    if (!canvas) return;
    ctx = canvas.getContext("2d");

    canvas.addEventListener("mousedown", function (ev) {
      dragging = true;
      lastX = ev.clientX;
      lastY = ev.clientY;
    });
    window.addEventListener("mouseup", function () {
      dragging = false;
    });
    window.addEventListener("mousemove", function (ev) {
      if (!dragging) return;
      var dx = ev.clientX - lastX;
      var dy = ev.clientY - lastY;
      lastX = ev.clientX;
      lastY = ev.clientY;
      cam.yaw += dx * 0.008;
      cam.pitch = Math.max(-0.15, Math.min(1.48, cam.pitch + dy * 0.007));
      renderFrame();
    });
    canvas.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      cam.zoom = Math.max(0.45, Math.min(2.6, cam.zoom * (ev.deltaY > 0 ? 0.92 : 1.08)));
      renderFrame();
    }, { passive: false });

    document.querySelectorAll("[data-cam-preset]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var preset = btn.getAttribute("data-cam-preset");
        autoRotate = false;
        if (preset === "iso") { cam.yaw = 0.72; cam.pitch = 0.48; cam.zoom = 1.0; }
        else if (preset === "front") { cam.yaw = 3.14159; cam.pitch = 0.14; cam.zoom = 1.05; }
        else if (preset === "side") { cam.yaw = 1.5708; cam.pitch = 0.14; cam.zoom = 1.05; }
        else if (preset === "back") { cam.yaw = 0.0; cam.pitch = 0.14; cam.zoom = 1.05; }
        else if (preset === "top") { cam.yaw = 0.0; cam.pitch = 1.48; cam.zoom = 0.95; }
        else if (preset === "interior") { cam.yaw = 0.65; cam.pitch = 0.78; cam.zoom = 1.35; cutawayRoof = true; var cr = document.getElementById("chk-cutaway-roof"); if (cr) cr.checked = true; }
        renderFrame();
      });
    });

    var rotBtn = document.getElementById("btn-toggle-rotate");
    if (rotBtn) {
      rotBtn.addEventListener("click", function () {
        autoRotate = !autoRotate;
        rotBtn.textContent = autoRotate ? "Pause 360° Rotation" : "Auto-Rotate 360°";
      });
    }
    var floorSel = document.getElementById("sel-3d-floor");
    if (floorSel) {
      floorSel.addEventListener("change", function () {
        floorFilter = floorSel.value;
        renderFrame();
      });
    }
    var themeSel = document.getElementById("sel-3d-theme");
    if (themeSel) {
      themeSel.addEventListener("change", function () {
        activeTheme = themeSel.value;
        fetchScene(activeTheme);
      });
    }
    var footChk = document.getElementById("chk-xray-footings");
    if (footChk) {
      footChk.addEventListener("change", function () {
        showFootings = footChk.checked;
        renderFrame();
      });
    }
    var cutChk = document.getElementById("chk-cutaway-roof");
    if (cutChk) {
      cutChk.addEventListener("change", function () {
        cutawayRoof = cutChk.checked;
        renderFrame();
      });
    }

    // Phase 7 Render Preset switcher
    var presetSel = document.getElementById("sel-render-preset");
    if (presetSel) {
      presetSel.addEventListener("change", function () {
        var val = presetSel.value;
        if (val === "daylight_exterior") {
          cam.yaw = 0.72; cam.pitch = 0.38; cam.zoom = 1.05; cutawayRoof = false;
          skyColors = ["#dbeefe", "#f7fbff"]; sunLight = [0.55, 0.78, 0.32];
        } else if (val === "golden_hour_exterior") {
          cam.yaw = -0.68; cam.pitch = 0.32; cam.zoom = 1.12; cutawayRoof = false;
          skyColors = ["#fde2c4", "#fef6ec"]; sunLight = [-0.72, 0.45, 0.52];
        } else if (val === "cutaway_interior") {
          cam.yaw = 0.65; cam.pitch = 0.80; cam.zoom = 1.35; cutawayRoof = true;
          skyColors = ["#e6f1fa", "#f8fafc"]; sunLight = [0.35, 0.88, 0.32];
        } else if (val === "axonometric_bim") {
          cam.yaw = 0.785; cam.pitch = 0.62; cam.zoom = 0.98; cutawayRoof = false;
          skyColors = ["#e2e8f0", "#f8fafc"]; sunLight = [0.45, 0.75, 0.48];
        }
        renderFrame();
      });
    }

    // Phase 7 PNG Snapshot Export
    var snapBtn = document.getElementById("btn-capture-png");
    if (snapBtn) {
      snapBtn.addEventListener("click", function () {
        if (!canvas) return;
        var a = document.createElement("a");
        a.download = "ai_bim_render_snapshot.png";
        a.href = canvas.toDataURL("image/png");
        a.click();
      });
    }

    // Phase 7 4-Stage Construction Sequence Player
    var STAGE_ROLES = [
      ["plot", "footing", "plinth"],
      ["plot", "footing", "plinth", "column", "slab", "wall_ext", "wall_int"],
      ["plot", "footing", "plinth", "column", "slab", "wall_ext", "wall_int", "stair", "door", "window"],
      null
    ];
    var animSlider = document.getElementById("rng-anim-stage");
    var animLabel = document.getElementById("lbl-anim-stage");
    var STAGE_TITLES = [
      "Stage 1 (25%): Footings & Plinth Substructure",
      "Stage 2 (65%): RCC Columns, Slabs & Masonry Walls",
      "Stage 3 (85%): Staircases, Doors, Windows & MEP Core",
      "Stage 4 (100%): Roof Parapet, OHT & Complete Building"
    ];

    function applyAnimStage(idx) {
      var clamped = Math.max(0, Math.min(3, idx));
      animRolesFilter = STAGE_ROLES[clamped];
      if (animSlider) animSlider.value = String(clamped + 1);
      if (animLabel) animLabel.textContent = STAGE_TITLES[clamped];
      renderFrame();
    }

    if (animSlider) {
      animSlider.addEventListener("input", function () {
        applyAnimStage(parseInt(animSlider.value, 10) - 1);
      });
    }
    var animBtn = document.getElementById("btn-play-animation");
    if (animBtn) {
      animBtn.addEventListener("click", function () {
        if (animTimer) {
          window.clearInterval(animTimer);
          animTimer = null;
          animBtn.textContent = "Play 4-Phase Build Animation →";
          animRolesFilter = null;
          renderFrame();
          return;
        }
        var cur = 0;
        applyAnimStage(cur);
        animBtn.textContent = "Stop Construction Animation";
        animTimer = window.setInterval(function () {
          cur = (cur + 1) % 4;
          applyAnimStage(cur);
        }, 1600);
      });
    }

    fetchScene(activeTheme);
    window.requestAnimationFrame(tickOrbit);
  });
})();
