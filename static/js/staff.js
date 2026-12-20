/* Xodim panellari: Oshxona ekrani (KDS), Kuryer, Menejer.
 * Ma'lumot AJAX polling bilan yangilanadi (sahifa yashirin bo'lsa — to'xtaydi), tugmalar JSON POST qiladi.
 * Backend: apps/dashboard/staff_views.py
 */
(function () {
  const t = (s) => (window.gettext ? window.gettext(s) : s);
  const tf = (s, ...a) => (window.interpolate ? window.interpolate(t(s), a) : s);
  // Leaflet tooltip/divIcon matnni HTML sifatida qo'yadi — mijoz kiritgan matn (ism, manzil) albatta escape qilinadi (XSS)
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const money = (v) => Math.round(Number(v) || 0).toLocaleString("ru-RU").replace(/,/g, " ");

  /* ---- Ovozli signal (Web Audio API). Brauzer birinchi bosishdan keyingina ovozga ruxsat beradi. ---- */
  let audioCtx = null;
  function unlockAudio() {
    try {
      audioCtx ||= new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === "suspended") audioCtx.resume();
    } catch {
      /* ovoz yo'q */
    }
  }
  ["click", "touchstart", "keydown"].forEach((e) => document.addEventListener(e, unlockAudio, { once: true, passive: true }));
  function beep(times = 3) {
    if (!audioCtx) return;
    const now = audioCtx.currentTime;
    for (let i = 0; i < times; i++) {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = "square";
      osc.frequency.value = i % 2 ? 660 : 880;
      gain.gain.setValueAtTime(0.0001, now + i * 0.28);
      gain.gain.exponentialRampToValueAtTime(0.25, now + i * 0.28 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + i * 0.28 + 0.22);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(now + i * 0.28);
      osc.stop(now + i * 0.28 + 0.25);
    }
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  }

  /* ---- Real-time: WebSocket /ws/staff/ (apps/dashboard/consumers.py). Buyurtma hodisasi kelsa — panel darhol
   * feed'ni qayta so'raydi (yangi buyurtma bo'lsa ovoz shu yerda chalinadi). Uzilsa — 1→30 s oralig'ida qayta ulanadi;
   * ulanish yo'q paytda oddiy polling ishlayveradi. */
  function liveSocket(onEvent, onState) {
    if (!("WebSocket" in window)) return;
    let delay = 1000;
    let ping = null;
    let debounce = null;
    const connect = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/staff/`);
      ws.onopen = () => {
        delay = 1000;
        onState(true);
        ping = setInterval(() => ws.readyState === 1 && ws.send('{"type":"ping"}'), 25_000);
      };
      ws.onmessage = (e) => {
        let msg;
        try {
          msg = JSON.parse(e.data);
        } catch {
          return;
        }
        if (msg.type !== "order") return;
        clearTimeout(debounce); // bir vaqtda bir nechta hodisa → bitta so'rov
        debounce = setTimeout(() => onEvent(msg), 150);
      };
      ws.onclose = (e) => {
        clearInterval(ping);
        onState(false);
        if (e.code === 4403) return; // ruxsat yo'q — qayta urinmaymiz
        setTimeout(connect, delay);
        delay = Math.min(delay * 2, 30_000);
      };
    };
    connect();
  }

  /** Umumiy: WebSocket + zaxira polling + amal yuborish */
  // Xodim buyurtmani bekor qiladi: sababi majburiy (server ham tekshiradi)
  function askCancel(panel, o) {
    const reason = prompt(tf("Why are you cancelling order #%s? (required)", o.id));
    if (reason === null) return;
    if (reason.trim().length < 3) return Alpine.store("toast").show(t("Please write the reason for cancellation."));
    panel.act({ action: "cancel", order: o.id, reason: reason.trim() }, o.id);
  }

  function livePanel(urls, initial, intervalMs) {
    return {
      d: initial || null,
      busy: null,
      sound: true,
      lastError: "",
      live: false, // WebSocket ulangan
      _timer: null,
      _tick: null,
      now: Date.now(),
      init() {
        if (!this.d) this.refresh();
        liveSocket(() => this.refresh(), (on) => {
          this.live = on;
          if (on) this.refresh(); // qayta ulanganda — o'tkazib yuborilganlarni olamiz
        });
        // Zaxira: WebSocket bo'lsa ham vaqti-vaqti bilan (bot boshqa jarayonda, Redis'siz hodisa kelmasligi mumkin)
        this._timer = setInterval(() => !document.hidden && this.refresh(), intervalMs);
        this._tick = setInterval(() => (this.now = Date.now()), 1000);
        document.addEventListener("visibilitychange", () => !document.hidden && this.refresh());
        this.$watch("d", (v, old) => this.onData && this.onData(v, old));
        this.onData && this.onData(this.d, null);
      },
      destroy() {
        clearInterval(this._timer);
        clearInterval(this._tick);
      },
      async refresh() {
        try {
          const res = await fetch(urls.feed, { headers: { Accept: "application/json" }, credentials: "same-origin" });
          if (res.status === 403 || res.redirected) return location.reload();
          if (!res.ok) throw new Error(res.status);
          this.d = await res.json();
          this.lastError = "";
        } catch {
          this.lastError = t("No connection. Check your internet and try again.");
        }
      },
      async act(body, key) {
        if (this.busy) return;
        this.busy = key || true;
        const res = await window.postJSON(urls.action, body);
        this.busy = null;
        if (res.ok && res.data?.ok) this.d = res.data;
        const msg = res.data?.message || res.data?.error || res.data?.errors?.form;
        if (msg) Alpine.store("toast").show(msg);
        if (!res.ok) this.refresh();
      },
      minutesSince(iso) {
        return iso ? Math.max(0, Math.floor((this.now - new Date(iso).getTime()) / 60000)) : 0;
      },
      clock(iso) {
        if (!iso) return "";
        const s = Math.max(0, Math.floor((this.now - new Date(iso).getTime()) / 1000));
        return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
      },
      hm(iso) {
        return iso ? new Date(iso).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Tashkent" }) : "";
      },
      money,
    };
  }

  /* ---------------- Xarita: Leaflet (OpenStreetMap) + OSRM marshrut (bepul, kalitsiz) ---------------- */
  const OSRM = "https://router.project-osrm.org/route/v1/driving/";
  const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  const COLORS = { free: "#34d399", busy: "#38bdf8", offline: "#9ca3af", branch: "#FF5D29", dest: "#f59e0b", me: "#38bdf8" };

  function baseMap(L, el, center, zoom = 13) {
    const map = L.map(el, { zoomControl: false }).setView([center.lat, center.lng], zoom);
    L.control.zoom({ position: "bottomright" }).addTo(map);
    L.tileLayer(TILES, { maxZoom: 19, attribution: "© OpenStreetMap", referrerPolicy: "strict-origin-when-cross-origin" }).addTo(map);
    setTimeout(() => map.invalidateSize(), 80);
    return map;
  }
  function pin(L, color, text = "", size = 28) {
    const html = `<span style="display:flex;align-items:center;justify-content:center;width:${size}px;height:${size}px;border-radius:9999px;background:${color};border:3px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,.45);font-size:${Math.round(size * 0.5)}px;line-height:1">${text}</span>`;
    return L.divIcon({ className: "", html, iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
  }
  /** Ko'chalar bo'ylab yo'l: {coords: [[lat,lng]...], km, min} yoki null (OSRM javob bermasa) */
  async function osrmRoute(from, to) {
    try {
      const url = `${OSRM}${from.lng},${from.lat};${to.lng},${to.lat}?overview=full&geometries=geojson`;
      const res = await fetch(url);
      if (!res.ok) return null;
      const r = (await res.json()).routes?.[0];
      if (!r) return null;
      return { coords: r.geometry.coordinates.map(([lng, lat]) => [lat, lng]), km: r.distance / 1000, min: Math.max(1, Math.round(r.duration / 60)) };
    } catch {
      return null;
    }
  }
  function metersBetween(a, b) {
    const R = 6371000, rad = (d) => (d * Math.PI) / 180;
    const x = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lng - a.lng) / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(x));
  }
  window.pzMaps = { baseMap, pin, osrmRoute, metersBetween, COLORS };

  /** Kuryerlar xaritasi (menejer paneli, Super Admin filial sahifasi): markerlar har yangilanishda */
  function courierLayer() {
    return {
      map: null,
      layer: null,
      fitted: false,
      _seenCouriers: null, // Online kuryerlar ro'yxati (o'zgarsa — xarita qayta moslanadi)
      async drawCouriers(d) {
        if (!d || !this.$refs.map) return;
        let L;
        try {
          L = await window.loadLeaflet();
        } catch {
          return;
        }
        // Xaritada faqat ishdagi (Online) kuryerlar: "Ishni tugatish" bosilgach kuryer xaritadan yo'qoladi
        const withPos = (d.couriers || []).filter((c) => c.online && c.lat !== null);
        const center = d.branch || withPos[0] || { lat: 41.311081, lng: 69.240562 };
        if (!this.map) this.map = baseMap(L, this.$refs.map, center, 13);
        if (this.layer) this.layer.remove();
        this.layer = L.layerGroup().addTo(this.map);
        const pts = [];
        if (d.branch) {
          L.marker([d.branch.lat, d.branch.lng], { icon: pin(L, COLORS.branch, "🍕", 34) }).addTo(this.layer).bindTooltip(esc(d.branch.name));
          pts.push([d.branch.lat, d.branch.lng]);
        }
        (d.orders || []).filter((o) => o.lat !== null && o.type === "delivery").forEach((o) => {
          L.marker([o.lat, o.lng], { icon: pin(L, COLORS.dest, "🏠", 24) }).addTo(this.layer)
            .bindTooltip(esc(`#${o.id} · ${o.customer}${o.courierName ? " · 🛵 " + o.courierName : ""}`));
          pts.push([o.lat, o.lng]);
        });
        withPos.forEach((c) => {
          const color = c.gps ? COLORS[c.state] : COLORS.offline;
          const ago = !c.gps && c.seenAt ? ` (${Math.max(1, Math.round((Date.now() - new Date(c.seenAt)) / 60000))} min)` : "";
          L.marker([c.lat, c.lng], { icon: pin(L, color, "🛵", 30), opacity: c.gps ? 1 : 0.55, zIndexOffset: c.online ? 1000 : 0 }).addTo(this.layer)
            .bindTooltip(esc(`${c.name} · ${c.state === "free" ? t("Online (free)") : c.state === "busy" ? t("On the way") : t("Offline")}${c.gps ? "" : " · " + t("GPS off") + ago}`));
          pts.push([c.lat, c.lng]);
        });
        // Yangi kuryer ishni boshlab xaritaga chiqsa — u ham ko'rinadigan qilib qayta moslanadi
        const onlineIds = withPos.filter((c) => c.online).map((c) => c.id).sort().join(",");
        if (onlineIds !== this._seenCouriers) {
          if (this._seenCouriers !== null) this.fitted = false;
          this._seenCouriers = onlineIds;
        }
        if (!this.fitted && pts.length === 1) {
          this.map.setView(pts[0], 14);
          this.fitted = true;
        } else if (!this.fitted && pts.length > 1) {
          this.map.fitBounds(pts, { padding: [30, 30], maxZoom: 15 });
          this.fitted = true;
        }
      },
    };
  }

  /* ---- Kuryer GPS: watchPosition → serverga (har ~8 s yoki 25 m dan keyin) ---- */
  const GPS_KEY = "pz_courier_gps";

  document.addEventListener("alpine:init", () => {
    /* ================= Oshxona ekrani ================= */
    Alpine.data("kitchenBoard", (urls, target) => ({
      ...livePanel(urls, null, 5000),
      target,
      seen: null,
      onData(d) {
        if (!d) return;
        const ids = new Set(d.queue.map((o) => o.id));
        if (this.seen && this.sound && [...ids].some((id) => !this.seen.has(id))) beep(3);
        this.seen = ids;
      },
      timerOf(o) {
        return o.status === "cooking" ? o.cookingAt || o.createdAt : o.createdAt;
      },
      level(o) {
        const m = this.minutesSince(o.createdAt);
        return m >= this.target ? "late" : m >= this.target * 0.66 ? "warn" : "ok";
      },
      start(o) {
        this.act({ action: "start", order: o.id }, o.id);
      },
      ready(o) {
        this.act({ action: "ready", order: o.id }, o.id);
      },
      fullscreen() {
        document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.();
      },
    }));

    /* ================= Kuryer ================= */
    Alpine.data("courierPanel", (urls, initial) => ({
      ...livePanel(urls, initial, 10000),
      seen: null,
      tips: {},
      codes: {},
      tick: 0,
      tab: "orders",
      // GPS: off | asking | on | denied | unsupported | weak
      gpsState: "off",
      pos: null,
      _watch: null,
      _lastSent: null,
      _sending: false,
      _wantOnline: false,
      // Navigator
      navMap: null,
      navLayer: null,
      meMarker: null,
      route: null,
      _routeFor: null,
      follow: true,

      init() {
        livePanel(urls, initial, 10000).init.call(this);
        setInterval(() => this.tick++, 1000); // qabul qilish taymeri
        if (!("geolocation" in navigator)) this.gpsState = "unsupported";
        else if (localStorage.getItem(GPS_KEY) === "1") this.startGps(false);
        this.$watch("d", () => this.updateNav());
      },
      get blocked() {
        return this.gpsState !== "on";
      },
      get current() {
        // Navigator nishoni: yo'ldagi buyurtma (mijozgacha), aks holda olib ketiladigani (filialgacha)
        const list = this.d?.orders || [];
        return list.find((o) => ["go", "arrive", "deliver"].includes(o.step)) || list[0] || null;
      },
      get target() {
        const o = this.current;
        if (!o) return null;
        if (o.step === "pickup") return o.branch ? { ...o.branch, label: "🍕 " + o.branch.name } : null;
        return o.dest ? { ...o.dest, label: "🏠 " + o.customer } : null;
      },
      startGps(goOnline = true) {
        unlockAudio();
        if (!("geolocation" in navigator)) {
          this.gpsState = "unsupported";
          return;
        }
        this._wantOnline = goOnline;
        if (this._watch !== null) navigator.geolocation.clearWatch(this._watch);
        this.gpsState = this.gpsState === "on" ? "on" : "asking";
        this._watch = navigator.geolocation.watchPosition(
          (p) => this.onPosition(p),
          (err) => {
            if (err.code === 1) {
              this.gpsState = "denied";
              localStorage.removeItem(GPS_KEY);
              if (this.d?.online) this.act({ action: "offline" }, "online");
            } else if (this.gpsState !== "on") {
              this.gpsState = "weak";
            }
          },
          { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 }
        );
      },
      stopWork() {
        if (this._watch !== null) navigator.geolocation.clearWatch(this._watch);
        this._watch = null;
        localStorage.removeItem(GPS_KEY);
        this.gpsState = "off";
        if (this.d?.online) this.act({ action: "offline" }, "online");
      },
      async onPosition(p) {
        const c = p.coords;
        this.pos = { lat: +c.latitude.toFixed(6), lng: +c.longitude.toFixed(6), accuracy: Math.round(c.accuracy || 0), heading: c.heading, speed: c.speed };
        const now = Date.now();
        const moved = this._lastSent ? metersBetween(this._lastSent, this.pos) : Infinity;
        const due = !this._lastSent || now - this._lastSent.at > 8000 || moved > 25;
        if (due && !this._sending) {
          this._sending = true;
          const res = await window.postJSON(urls.location, this.pos);
          this._sending = false;
          if (res.ok && res.data?.ok) {
            this._lastSent = { ...this.pos, at: now };
            if (this.d) this.d.gps = res.data.gps;
            if (this.gpsState !== "on") {
              this.gpsState = "on";
              localStorage.setItem(GPS_KEY, "1");
            }
            if (this._wantOnline && this.d && !this.d.online) {
              this._wantOnline = false;
              this.act({ action: "online" }, "online");
            }
          } else if (res.data?.error) {
            this.gpsState = "weak";
            this.lastError = res.data.error;
          }
        }
        this.updateNav();
      },
      toggleOnline() {
        unlockAudio();
        if (!this.d.online && this.blocked) return this.startGps(true);
        this.act({ action: this.d.online ? "offline" : "online" }, "online");
      },
      async updateNav() {
        const target = this.target;
        if (!target || !this.$refs.navmap) return;
        let L;
        try {
          L = await window.loadLeaflet();
        } catch {
          return;
        }
        const me = this.pos;
        if (!this.navMap) {
          this.navMap = baseMap(L, this.$refs.navmap, me || target, 15);
          this.navMap.on("dragstart", () => (this.follow = false));
        }
        if (!this.navLayer) this.navLayer = L.layerGroup().addTo(this.navMap);
        const key = `${target.lat},${target.lng}`;
        if (me) {
          if (!this.meMarker) this.meMarker = L.marker([me.lat, me.lng], { icon: pin(L, COLORS.me, "🛵", 34), zIndexOffset: 1000 }).addTo(this.navMap);
          else this.meMarker.setLatLng([me.lat, me.lng]);
          if (this.follow) this.navMap.panTo([me.lat, me.lng], { animate: true });
        }
        // Marshrut: nishon o'zgarganda, har 25 s da yoki 60 m dan ko'p yurilganda qayta chiziladi
        const stale = !this.route || this._routeFor?.key !== key || Date.now() - this._routeFor.at > 25000 ||
          (me && this._routeFor.from && metersBetween(this._routeFor.from, me) > 60);
        if (!stale || this._routing) return;
        this._routing = true;
        const from = me || this.d?.branch || target;
        const route = me ? await osrmRoute(from, target) : null;
        this._routing = false;
        this._routeFor = { key, at: Date.now(), from: me };
        this.route = route;
        this.navLayer.clearLayers();
        L.marker([target.lat, target.lng], { icon: pin(L, target.label.startsWith("🍕") ? COLORS.branch : COLORS.dest, esc(target.label.slice(0, 2)), 32) })
          .addTo(this.navLayer).bindTooltip(esc(target.label));
        if (route) {
          L.polyline(route.coords, { color: "#000", weight: 9, opacity: 0.35 }).addTo(this.navLayer);
          L.polyline(route.coords, { color: "#38bdf8", weight: 6, opacity: 0.95 }).addTo(this.navLayer);
          if (!this._fitted) {
            this.navMap.fitBounds(route.coords, { padding: [30, 30] });
            this._fitted = true;
          }
        } else if (me) {
          L.polyline([[me.lat, me.lng], [target.lat, target.lng]], { color: "#38bdf8", weight: 4, dashArray: "8 8" }).addTo(this.navLayer);
        }
      },
      recenter() {
        this.follow = true;
        if (this.pos && this.navMap) this.navMap.setView([this.pos.lat, this.pos.lng], 16);
      },
      onData(d) {
        if (!d) return;
        const ids = new Set(d.orders.map((o) => o.id));
        if (this.seen && this.sound && [...ids].some((id) => !this.seen.has(id))) {
          beep(4);
          Alpine.store("toast").show(t("New order!"));
          this._fitted = false;
        }
        // "Tayyor" bo'lgan buyurtma — yana signal
        const ready = new Set(d.orders.filter((o) => o.step === "pickup").map((o) => o.id));
        if (this._ready && [...ready].some((id) => !this._ready.has(id))) beep(2);
        this._ready = ready;
        this.seen = ids;
      },
      steps: [
        { key: "pickup", label: t("📦 Picked up") },
        { key: "go", label: t("🛵 On my way") },
        { key: "arrive", label: t("📍 Arrived") },
        { key: "deliver", label: t("✅ Delivered") },
      ],
      stepIndex(o) {
        return this.steps.findIndex((s) => s.key === o.step);
      },
      stepHint(o) {
        if (o.kitchen && o.step === "pickup") return t("👨‍🍳 Kitchen is still cooking — press “Picked up” when you take it");
        return {
          pickup: t("Pick up the order at the pizzeria"),
          go: t("Picked up — start the route"),
          arrive: t("On the way to the customer"),
          deliver: t("At the address — hand over the order"),
        }[o.step];
      },
      step(o) {
        const action = { pickup: "picked", go: "go", arrive: "arrived", deliver: "delivered" }[o.step];
        if (!action) return;
        if (action === "delivered" && o.needsCode && !(this.codes[o.id] || "").trim()) {
          Alpine.store("toast").show(t("Ask the customer for the 4-digit delivery code and enter it."));
          return;
        }
        if (action === "delivered" && !confirm(tf("Order #%s delivered?", o.id))) return;
        this._fitted = false;
        this.act({ action, order: o.id, tip: this.tips[o.id] || 0, code: this.codes[o.id] || "" }, o.id);
      },
      cancelOrder(o) {
        askCancel(this, o);
      },
      decline(o) {
        if (!confirm(tf("Pass order #%s to another courier?", o.id))) return;
        this.act({ action: "decline", order: o.id }, o.id);
      },
      acceptLeft(o) {
        void this.tick; // har soniya qayta hisoblanadi
        const ms = Math.max(0, new Date(o.acceptDeadline) - Date.now());
        const s = Math.floor(ms / 1000);
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      },
      buttonLabel(o) {
        return { pickup: t("📦 Picked up"), go: t("🛵 On my way"), arrive: t("📍 Arrived"), deliver: t("✅ Delivered") }[o.step];
      },
    }));

    /* ================= Menejer ================= */
    Alpine.data("managerPanel", (urls, initial) => ({
      cancelOrder(o) {
        askCancel(this, o);
      },
      ...livePanel(urls, initial, 8000),
      ...courierLayer(),
      seenReady: null,
      seenAll: null,
      onData(d) {
        if (!d) return;
        this.drawCouriers(d);
        // Tayyor, lekin kuryersiz yetkazish — signal
        const waiting = new Set(d.orders.filter((o) => o.status === "ready" && o.type === "delivery" && !o.courier).map((o) => o.id));
        if (this.seenReady && this.sound && [...waiting].some((id) => !this.seenReady.has(id))) beep(2);
        this.seenReady = waiting;
        // Yangi buyurtma tushdi — signal
        const all = new Set([...d.orders.map((o) => o.id), ...(d.awaitingPayment || []).map((o) => o.id)]);
        if (this.seenAll && [...all].some((id) => !this.seenAll.has(id))) {
          if (this.sound) beep(3);
          Alpine.store("toast").show(t("New order!"));
        }
        this.seenAll = all;
      },
      get counts() {
        const c = { free: 0, busy: 0, offline: 0 };
        (this.d?.couriers || []).forEach((x) => c[x.state]++);
        return c;
      },
      get onlineCouriers() {
        return (this.d?.couriers || []).filter((c) => c.online);
      },
      courierName(id) {
        return (this.d?.couriers || []).find((c) => c.id === id)?.name || "";
      },
      picked: {},
      assign(order, courierId) {
        this.act({ action: "assign", order: order.id, courier: courierId ? Number(courierId) : null }, order.id);
      },
      /** "Kuryerga biriktirish" tugmasi: ro'yxatda tanlangan (yoki birinchi bo'sh) kuryer. */
      assignSelected(order) {
        const id = this.picked[order.id] || order.courier || this.onlineCouriers.find((c) => c.state === "free")?.id || this.onlineCouriers[0]?.id;
        if (!id) return Alpine.store("toast").show(t("No online couriers. Ask a courier to turn on Online."));
        this.assign(order, id);
      },
      confirmPayment(o) {
        if (!confirm(tf("Payment for order #%s received on the card?", o.id))) return;
        this.act({ action: "confirm_payment", order: o.id }, "pay" + o.id);
      },
      acceptCash(c) {
        if (!confirm(tf("Accept %s so'm cash from %s?", money(c.cashDue), c.name))) return;
        this.act({ action: "accept_cash", courier: c.id }, "cash" + c.id);
      },
      toggle(kind) {
        this.act({ action: kind }, kind);
      },
    }));

    /* ================= Filial kuryerlari xaritasi (Super Admin) ================= */
    Alpine.data("courierMap", (urls) => ({
      ...livePanel(urls, null, 10000),
      ...courierLayer(),
      summary: "",
      /* Filial joylashuvini xaritadan o'zgartirish — faqat Super Admin (urls.location faqat unga beriladi) */
      canEditLocation: !!urls.location,
      editing: false,
      savingLocation: false,
      newPos: null,
      _editMarker: null,
      _editClick: null,
      async startEditLocation() {
        const b = this.d && this.d.branch;
        if (!b || !this.map) return;
        const L = await window.loadLeaflet();
        this.editing = true;
        this.newPos = { lat: b.lat, lng: b.lng };
        this._editMarker = L.marker([b.lat, b.lng], { draggable: true, icon: pin(L, COLORS.branch, "📍", 40), zIndexOffset: 3000 })
          .addTo(this.map)
          .on("dragend", (e) => this.setNewPos(e.target.getLatLng()));
        this._editClick = (e) => { this.setNewPos(e.latlng); this._editMarker.setLatLng(e.latlng); };
        this.map.on("click", this._editClick);
        this.map.setView([b.lat, b.lng], 16);
      },
      setNewPos(p) {
        this.newPos = { lat: +p.lat.toFixed(6), lng: +p.lng.toFixed(6) };
      },
      cancelEditLocation() {
        if (this._editMarker) this._editMarker.remove();
        if (this.map && this._editClick) this.map.off("click", this._editClick);
        this._editMarker = this._editClick = this.newPos = null;
        this.editing = false;
      },
      async saveLocation() {
        if (!this.newPos || this.savingLocation) return;
        this.savingLocation = true;
        const res = await window.postJSON(urls.location, this.newPos);
        this.savingLocation = false;
        const msg = res.data?.message || res.data?.error || res.data?.errors?.form;
        if (msg) Alpine.store("toast").show(msg);
        if (!res.ok || !res.data?.ok) return;
        this.cancelEditLocation();
        this.fitted = false;
        this.refresh();
      },
      onData(d) {
        if (!d) return;
        this.drawCouriers(d);
        const c = { free: 0, busy: 0, offline: 0 };
        d.couriers.forEach((x) => c[x.state]++);
        this.summary = tf("Free: %s · On the way: %s · Offline: %s", c.free, c.busy, c.offline);
      },
    }));
  });
})();
