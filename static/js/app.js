/* PizzaShop — Alpine.js komponentlari.
 * Bu fayl Alpine'dan OLDIN yuklanadi (ikkalasi ham `defer`), shuning uchun hammasi `alpine:init` ichida ro'yxatdan o'tadi.
 */

/* Savatcha brauzerda umumiy kalitda SAQLANMAYDI: u har bir mijozning o'z hisobiga bog'langan va serverda turadi
 * (apps/orders/models.py → AbandonedCart.lines). Eski versiyalardan qolgan umumiy kalit ochilishda o'chiriladi. */
const LEGACY_CART_KEYS = ["pizzashop_cart_v1"];
const PENDING_ADD_KEY = "pizzashop_pending_add"; // kirmasdan bosilgan "Savatchaga" — kirgach qo'shiladi
const WELCOME_KEY = "pizzashop_welcome"; // kirgandan keyin sahifa yangilanadi — salomlashuv xabari

/** Sahifadagi JSON (Django context processor): #auth-state, #checkout-config */
function pageJSON(id) {
  try {
    return JSON.parse(document.getElementById(id).textContent) || {};
  } catch {
    return {};
  }
}

/* Tarjima: gettext / interpolate — Django JavaScriptCatalog (/jsi18n/) beradi.
 * Katalog yuklanmasa ham sayt ishlashi uchun zaxira (matn inglizcha qoladi). */
window.gettext = window.gettext || ((s) => s);
window.interpolate = window.interpolate || ((fmt, args) => fmt.replace(/%s/g, () => String(args.shift())));
const t = (s) => window.gettext(s);
const tf = (s, ...args) => window.interpolate(window.gettext(s), args);

/** 79000 -> "79 000" */
/** Chiqishda: service worker sahifa keshini tozalaydi (shaxsiy ma'lumot umumiy qurilmada qolmasin). */
async function clearPrivatePageCache() {
  try {
    navigator.serviceWorker?.controller?.postMessage({ type: "logout" });
    if (window.caches) {
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => k.endsWith("-pages")).map((k) => caches.delete(k)));
    }
  } catch {
    /* Cache API yo'q */
  }
}
window.clearPrivatePageCache = clearPrivatePageCache;

/* CSP: inline onclick/onsubmit taqiqlangan — o'rniga data-atributlar (templates):
 *   data-confirm="Matn"  — forma / tugma: tasdiqlash oynasi;  data-autosubmit — select o'zgarsa forma yuboriladi;
 *   data-action="print|close|reload";  data-clear-cache — chiqish formasi: sahifa keshi tozalanadi. */
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
    e.preventDefault();
    e.stopImmediatePropagation();
    return;
  }
  if (form.hasAttribute("data-clear-cache")) clearPrivatePageCache();
}, true);
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-confirm]:not(form), [data-action]");
  if (!el) return;
  if (el.dataset.confirm && !window.confirm(el.dataset.confirm)) {
    e.preventDefault();
    e.stopImmediatePropagation();
    return;
  }
  const action = el.dataset.action;
  if (action === "print") window.print();
  else if (action === "close") window.close();
  else if (action === "reload") location.reload();
}, true);
document.addEventListener("change", (e) => {
  if (e.target.matches?.("select[data-autosubmit]")) e.target.form?.submit();
});

function formatSum(n) {
  return Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}
window.formatSum = formatSum;

document.addEventListener("alpine:initialized", () => Alpine.store("cart").applyPending());

document.addEventListener("alpine:init", () => {
  const dataEl = document.getElementById("products-data");
  const PRODUCTS = dataEl ? JSON.parse(dataEl.textContent) : [];
  const PRODUCT_MAP = Object.fromEntries(PRODUCTS.map((p) => [p.id, p]));
  // Bosh sahifada — butun menyu; taom sahifasida — faqat bir nechtasi (savatchadagi boshqalarini o'chirmaslik uchun)
  const FULL_MENU = !!document.getElementById("menu") && PRODUCTS.length > 0;

  /* ---------------- Light / Dark Mode (Sky & Night tugmasi: templates/partials/theme_toggle.html) ----------------
   * Dark — saytning asl holati; Light — <html class="theme-light">. Tanlov localStorage da saqlanadi,
   * sahifa yangilanganda base.html dagi kichik skript uni CSS yuklanishidan oldin qo'llaydi.
   */
  const THEME_KEY = "pizzashop_theme";
  Alpine.store("theme", {
    light: document.documentElement.classList.contains("theme-light"),
    get dark() {
      return !this.light;
    },
    toggle() {
      this.set(!this.light);
    },
    set(light) {
      const root = document.documentElement;
      root.classList.add("theme-anim");
      this.light = !!light;
      root.classList.toggle("theme-light", this.light);
      const meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.content = this.light ? "#FFF8F1" : "#1E0C00";
      try {
        localStorage.setItem(THEME_KEY, this.light ? "light" : "dark");
      } catch {
        /* localStorage yo'q (maxfiy rejim) — faqat shu sahifada */
      }
      clearTimeout(this._anim);
      this._anim = setTimeout(() => root.classList.remove("theme-anim"), 450);
    },
  });
  // Boshqa tabda rejim o'zgarsa — bu yerda ham
  window.addEventListener("storage", (e) => {
    if (e.key === THEME_KEY) Alpine.store("theme").set(e.newValue === "light");
  });

  /* ---------------- Toast ---------------- */
  Alpine.store("toast", {
    message: "",
    visible: false,
    _timer: null,
    show(message) {
      this.message = message;
      this.visible = true;
      clearTimeout(this._timer);
      this._timer = setTimeout(() => (this.visible = false), 2200);
    },
  });

  /* ---------------- Savatcha ----------------
   * Element: { key, productId, sizeId, ingredientIds, name, image, sizeLabel, extras, unitPrice, qty }
   * Narx bu yerda faqat ko'rsatish uchun. Buyurtma berilganda server narxni bazadan qayta hisoblaydi.
   */
  Alpine.store("cart", {
    items: [],
    open: false,
    owner: null, // savatcha egasi (mijoz ID). Mehmon — null, savatcha har doim bo'sh

    init() {
      LEGACY_CART_KEYS.forEach((k) => {
        try {
          localStorage.removeItem(k);
        } catch {
          /* localStorage yo'q */
        }
      });
      const cfg = pageJSON("checkout-config");
      this.owner = cfg.cartOwner || null;
      const saved = this.owner && Array.isArray(cfg.cart) ? cfg.cart : [];
      // Menyudan o'chirilgan yoki stop-listga tushgan taomlarni tashlab yuboramiz
      this.items = FULL_MENU
        ? saved.filter((i) => PRODUCT_MAP[i.productId]?.available && (!i.halfProductId || PRODUCT_MAP[i.halfProductId]?.available))
        : saved;
      // Sahifa yopilayotganda oxirgi o'zgarish yo'qolmasin
      window.addEventListener("pagehide", () => Alpine.store("checkout")?.flushCartSync());
    },
    /** Kirgan mijozmi? Faqat shunda savatchaga qo'shish va buyurtma berish mumkin. */
    get canUse() {
      return !!this.owner;
    },
    /** Mehmon: taomni eslab qolamiz va "Kirish / Ro'yxatdan o'tish" oynasini ochamiz. */
    requireLogin(items) {
      try {
        if (items?.length) sessionStorage.setItem(PENDING_ADD_KEY, JSON.stringify(items));
      } catch {
        /* sessionStorage yo'q */
      }
      Alpine.store("toast").show(t("Log in or sign up to add dishes to your cart"));
      Alpine.store("auth").openModal("login");
    },
    /** Kirgandan keyin (sahifa qayta yuklangach): kirmasdan bosilgan taomni savatchaga qo'shamiz. */
    applyPending() {
      if (!this.owner) return; // hali kirmagan — taom kirgunicha eslab turiladi (shu tab ichida)
      let pending = null;
      try {
        pending = JSON.parse(sessionStorage.getItem(PENDING_ADD_KEY));
        sessionStorage.removeItem(PENDING_ADD_KEY);
      } catch {
        return;
      }
      if (this.owner && Array.isArray(pending) && pending.length) this.addMany(pending);
    },
    /** Hisobdan chiqish: ekrandagi savatcha darhol bo'shaydi (serverdagisi saqlanib qoladi — qayta kirganda yuklanadi). */
    reset() {
      this.items = [];
      this.owner = null;
      this.open = false;
      try {
        sessionStorage.removeItem(PENDING_ADD_KEY);
      } catch {
        /* sessionStorage yo'q */
      }
    },
    persist() {
      Alpine.store("checkout")?.cartChanged();
    },
    get count() {
      return this.items.reduce((s, i) => s + i.qty, 0);
    },
    get total() {
      return this.items.reduce((s, i) => s + i.qty * i.unitPrice, 0);
    },
    /** true — qo'shildi; false — mehmon (kirish oynasi ochildi). */
    add(item) {
      if (!this.canUse) {
        this.requireLogin([item]);
        return false;
      }
      const existing = this.items.find((i) => i.key === item.key);
      if (existing) existing.qty = Math.min(existing.qty + item.qty, 50);
      else this.items.push(item);
      this.persist();
      Alpine.store("toast").show(tf("%s added to cart", item.name));
      return true;
    },
    /** "O'tgan safargidek" / sevimlilar: serverdan kelgan tayyor elementlar. */
    addMany(items) {
      if (!this.canUse) return this.requireLogin(items);
      items.forEach((item) => {
        const existing = this.items.find((i) => i.key === item.key);
        if (existing) existing.qty = Math.min(existing.qty + item.qty, 50);
        else this.items.push({ ...item });
      });
      this.persist();
      this.open = true;
    },
    change(key, delta) {
      const item = this.items.find((i) => i.key === key);
      if (!item) return;
      item.qty = Math.min(item.qty + delta, 50);
      if (item.qty <= 0) this.remove(key);
      else this.persist();
    },
    remove(key) {
      this.items = this.items.filter((i) => i.key !== key);
      this.persist();
    },
    clear() {
      this.items = [];
      this.persist();
    },
  });

  /* ---------------- Navbar: sticky + glass holati, mobil menyu, aktiv bo'lim (scrollspy) ---------------- */
  Alpine.data("navbar", () => ({
    mobileOpen: false,
    active: "home",
    scrolled: false,
    init() {
      // Ish vaqti qatori (#top-bar) ekrandan chiqishi bilan navbar "glass" ko'rinishga o'tadi.
      // Har bir scroll hodisasida hisoblash yo'q — IntersectionObserver o'zi xabar beradi.
      const topBar = document.getElementById("top-bar");
      if (topBar) {
        new IntersectionObserver(([entry]) => (this.scrolled = !entry.isIntersecting)).observe(topBar);
      }
      const sections = ["home", "menu", "events", "about"].map((id) => document.getElementById(id)).filter(Boolean);
      const observer = new IntersectionObserver(
        (entries) => entries.forEach((e) => e.isIntersecting && (this.active = e.target.id)),
        { rootMargin: "-45% 0px -50% 0px" }
      );
      sections.forEach((s) => observer.observe(s));
    },
  }));

  /* ---------------- Ish vaqti (Toshkent vaqti bo'yicha, har 30 soniyada yangilanadi) ---------------- */
  Alpine.data("workHours", (opening, closing, acceptOrders) => ({
    now: new Date(),
    init() {
      setInterval(() => (this.now = new Date()), 30_000);
    },
    toMinutes(hhmm) {
      const [h, m] = hhmm.split(":").map(Number);
      return h * 60 + m;
    },
    get currentMinutes() {
      const parts = new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Tashkent",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }).formatToParts(this.now);
      const get = (t) => Number(parts.find((p) => p.type === t).value);
      return get("hour") * 60 + get("minute");
    },
    get isOpen() {
      if (!acceptOrders) return false;
      const o = this.toMinutes(opening);
      const c = this.toMinutes(closing);
      const t = this.currentMinutes;
      if (o === c) return true; // 24/7 (masalan 00:00 – 00:00)
      return o < c ? t >= o && t < c : t >= o || t < c; // yarim tundan o'tadigan ish vaqti
    },
    get label() {
      if (this.isOpen) return tf("Open: %s", opening === closing ? "24/7" : `${opening} – ${closing}`);
      if (!acceptOrders) return t("We are not taking orders right now");
      // Yopilgandan keyin (kechqurun) — ertaga; yarim tundan keyin, ochilishdan oldin — bugun
      return this.currentMinutes < this.toMinutes(opening)
        ? tf("We are closed now, we open today at %s · pre-orders are available", opening)
        : tf("We are closed now, we open tomorrow at %s · pre-orders are available", opening);
    },
  }));

  /* ---------------- Menyu: kategoriya filtri + "Show more" ---------------- */
  /** Qidiruv uchun: kichik harf, apostrof turlari (ʻ ’ ` ') va diakritikalar olib tashlanadi. */
  const norm = (str) => (str || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ'`ʻʼ‘’]/g, "").replace(/ё/g, "е");
  const SEARCH_INDEX = Object.fromEntries(
    PRODUCTS.map((p) => [p.id, norm([p.name, p.description, ...(p.combo || [])].join(" "))])
  );

  Alpine.data("menuFilter", (pageSize = 4) => ({
    active: "all",
    expanded: false,
    query: "",
    pageSize,
    get filteredIds() {
      const words = norm(this.query).split(/\s+/).filter(Boolean);
      return PRODUCTS.filter((p) => (this.active === "all" || p.categories.includes(this.active))
        && words.every((w) => SEARCH_INDEX[p.id].includes(w))).map((p) => p.id);
    },
    isVisible(id) {
      const index = this.filteredIds.indexOf(id);
      return index !== -1 && (this.expanded || !!this.query.trim() || index < this.pageSize);
    },
    get hasMore() {
      return !this.query.trim() && this.filteredIds.length > this.pageSize;
    },
    select(slug) {
      this.active = slug;
      this.expanded = false;
    },
  }));

  /* ---------------- Pitsa kartochkasi: o'lcham, masalliq, son → narx real vaqtda ---------------- */
  Alpine.data("pizzaCard", (id) => ({
    p: PRODUCT_MAP[id],
    sizeId: null,
    qty: 1,
    extras: [],
    extrasOpen: false,
    justAdded: false,
    reviewsOpen: false,
    favBusy: false,
    dough: "classic", // classic | thin (faqat pitsalar)
    halfId: null, // yarim-yarim: ikkinchi yarmi
    halfOpen: false,

    init() {
      this.sizeId = this.p.defaultSizeId;
    },
    async toggleFavorite() {
      const auth = Alpine.store("auth");
      if (!auth.user) return auth.openModal("login");
      if (this.favBusy || !CFG.urls?.favorite) return;
      this.favBusy = true;
      this.p.favorite = !this.p.favorite; // darhol ko'rsatamiz, xato bo'lsa qaytaramiz
      const res = await postJSON(CFG.urls.favorite, { productId: this.p.id });
      this.favBusy = false;
      if (!res.ok) {
        this.p.favorite = !this.p.favorite;
        return Alpine.store("toast").show(res.data?.errors?.form || t("Something went wrong. Please try again."));
      }
      this.p.favorite = res.data.favorite;
      Alpine.store("toast").show(res.data.favorite ? t("Added to favorites") : t("Removed from favorites"));
    },
    get size() {
      return this.p.sizes.find((s) => s.id === this.sizeId) || this.p.sizes[0];
    },
    get extrasPrice() {
      return this.p.ingredients.filter((i) => this.extras.includes(i.id)).reduce((s, i) => s + i.price, 0);
    },
    /** Ikkinchi yarmi bo'la oladigan pitsalar: shu o'lchami bor, mavjud, yarim-yarimga ruxsat berilgan. */
    get halfOptions() {
      if (!this.p.allowHalf || !this.size?.isPizza) return [];
      return PRODUCTS.filter((x) => x.id !== this.p.id && x.allowHalf && x.available && x.sizes.some((s) => s.label === this.size.label));
    },
    get half() {
      return this.halfId ? PRODUCT_MAP[this.halfId] : null;
    },
    get halfSize() {
      return this.half ? this.half.sizes.find((s) => s.label === this.size?.label) : null;
    },
    chooseHalf(hid) {
      this.halfId = this.halfId === hid ? null : hid;
      if (this.halfId) this.extras = []; // yarim-yarimga qo'shimcha masalliq qo'shilmaydi
      this.halfOpen = false;
    },
    get unitPrice() {
      if (this.half && this.halfSize) return Math.max(this.size.price, this.halfSize.price);
      return (this.size ? this.size.price : 0) + this.extrasPrice;
    },
    get total() {
      return this.unitPrice * this.qty;
    },
    toggleExtra(ingId) {
      this.extras = this.extras.includes(ingId) ? this.extras.filter((x) => x !== ingId) : [...this.extras, ingId];
    },
    inc() {
      this.qty = Math.min(this.qty + 1, 50);
    },
    dec() {
      this.qty = Math.max(this.qty - 1, 1);
    },
    order() {
      if (!this.p.available || !this.size) return;
      if (this.halfId && !this.halfSize) this.halfId = null; // o'lcham o'zgardi — ikkinchi yarmida bunday o'lcham yo'q
      const ingredientIds = this.halfId ? [] : [...this.extras].sort((a, b) => a - b);
      const dough = this.size.isPizza ? this.dough : "";
      const extras = this.p.ingredients.filter((i) => ingredientIds.includes(i.id)).map((i) => i.name);
      if (dough === "thin") extras.unshift(t("thin dough"));
      const added = Alpine.store("cart").add({
        key: `${this.p.id}:${this.size.id}:${ingredientIds.join(",")}:${this.halfId || ""}:${dough}`,
        productId: this.p.id,
        sizeId: this.size.id,
        ingredientIds,
        halfProductId: this.halfId,
        dough,
        name: this.half ? `½ ${this.p.name} + ½ ${this.half.name}` : this.p.name,
        image: this.p.image,
        sizeLabel: this.size.isPizza ? `${this.size.label} ${t("cm")}` : this.size.label,
        extras,
        unitPrice: this.unitPrice,
        basePrice: this.half ? this.unitPrice : this.size.price,
        isPizza: !!this.size.isPizza,
        qty: this.qty,
      });
      if (!added) return; // mehmon — kirish oynasi ochildi, tanlov saqlanadi
      this.halfId = null;
      this.dough = "classic";
      this.justAdded = true;
      setTimeout(() => (this.justAdded = false), 1200);
      this.qty = 1;
      this.extras = [];
      this.extrasOpen = false;
    },
  }));

  /* ---------------- "Cooking process" video modal: seek, ±10s, mute, fullscreen ---------------- */
  Alpine.data("videoPlayer", () => ({
    open: false,
    playing: false,
    current: 0,
    duration: 0,
    muted: false,
    volume: 1,
    rate: 1,
    pipSupported: !!document.pictureInPictureEnabled,

    get video() {
      return this.$refs.video;
    },
    show() {
      this.open = true;
      document.body.style.overflow = "hidden";
      this.$nextTick(() => this.video.play().catch(() => {}));
    },
    hide() {
      if (document.fullscreenElement) document.exitFullscreen();
      this.video.pause();
      this.open = false;
      document.body.style.overflow = "";
    },
    toggle() {
      this.video.paused ? this.video.play() : this.video.pause();
    },
    seek(value) {
      this.video.currentTime = Number(value);
    },
    skip(seconds) {
      this.video.currentTime = Math.min(Math.max(this.video.currentTime + seconds, 0), this.duration || 0);
    },
    toggleMute() {
      this.video.muted = !this.video.muted;
      this.muted = this.video.muted;
      if (!this.muted && this.volume === 0) this.setVolume(0.5);
    },
    setVolume(v) {
      this.volume = Math.min(Math.max(Number(v), 0), 1);
      this.video.volume = this.volume;
      this.video.muted = this.muted = this.volume === 0;
    },
    setRate(r) {
      this.rate = r;
      this.video.playbackRate = r;
    },
    async pip() {
      try {
        if (document.pictureInPictureElement) await document.exitPictureInPicture();
        else await this.video.requestPictureInPicture();
      } catch {
        /* brauzer ruxsat bermadi */
      }
    },
    fullscreen() {
      const frame = this.$refs.frame;
      if (document.fullscreenElement) document.exitFullscreen();
      else if (frame.requestFullscreen) frame.requestFullscreen();
      else if (this.video.webkitEnterFullscreen) this.video.webkitEnterFullscreen(); // iOS Safari
    },
    onKey(e) {
      if (!this.open) return;
      const actions = {
        Escape: () => this.hide(),
        " ": () => this.toggle(),
        ArrowRight: () => this.skip(5),
        ArrowLeft: () => this.skip(-5),
        f: () => this.fullscreen(),
      };
      if (actions[e.key]) {
        e.preventDefault();
        actions[e.key]();
      }
    },
    time(t) {
      if (!Number.isFinite(t)) return "0:00";
      const m = Math.floor(t / 60);
      const s = Math.floor(t % 60).toString().padStart(2, "0");
      return `${m}:${s}`;
    },
    get progress() {
      return this.duration ? (this.current / this.duration) * 100 : 0;
    },
  }));

  /* ---------------- Autentifikatsiya: Log in / Sign up / Forgot password ----------------
   * Django backend: /auth/login/, /auth/signup/, /auth/password-reset/, /auth/logout/ (#auth-state JSON).
   */
  const AUTH_STATE = (() => {
    try {
      return JSON.parse(document.getElementById("auth-state").textContent) || {};
    } catch {
      return {};
    }
  })();
  // Ko'rinish (rang, matn). Yo'naltirish manzilini server beradi.
  const ROLES = {
    super_admin: {
      label: t("Super Admin"),
      badge: "bg-brand-grad text-white",
      panel: t("Admin panel"),
      path: "/dashboard/admin/",  // → admin bosh sahifasi (manzili maxfiy, server yo'naltiradi)
      cta: t("Open admin panel"),
      about: t("Full access: dishes, prices, photos, promo codes, staff and financial reports."),
    },
    manager: {
      label: t("Manager"),
      badge: "bg-amber-400/15 text-amber-300",
      panel: t("Orders board"),
      path: "/dashboard/manager/",
      cta: t("Open orders board"),
      about: t("Accept new orders, change their status and move sold-out dishes to the stop-list."),
    },
    courier: {
      label: t("Courier"),
      badge: "bg-sky-400/15 text-sky-300",
      panel: t("My deliveries"),
      path: "/dashboard/courier/",
      cta: t("Open my deliveries"),
      about: t("See the deliveries assigned to you with the customer's address and mark them as delivered."),
    },
    customer: {
      label: t("Customer"),
      badge: "bg-emerald-400/15 text-emerald-300",
      panel: t("My account"),
      path: "/profile/",
      cta: t("Continue to menu"),
      about: t("Order history, saved addresses and your cashback balance."),
    },
  };

  const csrfToken = () => {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return (m && decodeURIComponent(m[1])) || document.querySelector('meta[name="csrf-token"]')?.content || "";
  };

  /** JSON POST. Javob: { ok, status, data }. Tarmoq xatosida ham tushunarli xabar qaytaradi. */
  async function postJSON(url, body) {
    try {
      const res = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken(), Accept: "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      return { ok: res.ok, status: res.status, data };
    } catch {
      return { ok: false, status: 0, data: { errors: { form: t("No connection. Check your internet and try again.") } } };
    }
  }
  window.postJSON = postJSON; // xodim panellari (static/js/staff.js)

  Alpine.store("auth", {
    user: null,
    panelUrl: null,
    modal: false,
    view: "login",
    roles: ROLES,

    init() {
      this.user = AUTH_STATE.user || null;
      this.panelUrl = AUTH_STATE.panelUrl || null;
      // Kirish / ro'yxatdan o'tishdan keyin sahifa yangilanadi — salomlashuv shu yerda
      try {
        const hello = sessionStorage.getItem(WELCOME_KEY);
        sessionStorage.removeItem(WELCOME_KEY);
        if (hello && this.user) setTimeout(() => Alpine.store("toast").show(tf("Welcome, %s!", this.user.name)), 300);
      } catch {
        /* sessionStorage yo'q */
      }
      const fromHash = () => {
        const h = location.hash.slice(1);
        if (h === "login" || h === "signup") this.openModal("login");
        if (h === "staff") this.openModal("staff");
      };
      fromHash();
      window.addEventListener("hashchange", fromHash);
      this.telegramWebAppLogin();
    },
    /** Telegram Mini App ichida ochilgan bo'lsa: initData orqali parolsiz kirish (server imzoni tekshiradi). */
    async telegramWebAppLogin() {
      // Mini App boshqa sahifadan (masalan BotFather'dagi tugma "/" ga qaragan) ochilgan bo'lsa ham:
      // Telegram manzilga #tgWebAppData=... qo'shadi — shunda skriptni shu yerning o'zida yuklaymiz
      if (!(window.Telegram && window.Telegram.WebApp) && /tgWebApp/.test(location.hash)) {
        await new Promise((resolve) => {
          const s = document.createElement("script");
          s.src = "https://telegram.org/js/telegram-web-app.js";
          s.onload = s.onerror = resolve;
          document.head.appendChild(s);
        });
      }
      const tg = window.Telegram && window.Telegram.WebApp;
      if (!tg || !tg.initData) return;
      tg.ready();
      tg.expand();
      if (this.user) {
        if (!this.user.phone) this.askTelegramPhone(tg);
        return;
      }
      const res = await postJSON(AUTH_STATE.urls.telegramWebapp, { initData: tg.initData });
      if (!res.ok) {
        Alpine.store("toast").show(res.data?.errors?.form || t("Something went wrong. Please try again."));
        return;
      }
      // Yangi sessiya bilan CSRF token o'zgaradi — sahifani yangilaymiz (mijozning savatchasi serverdan yuklanadi)
      window.location.reload();
    },
    /** Telegram Mini App'ga telefonni bermaydi — bir marta so'raymiz (requestContact, Bot API 6.9+). */
    askTelegramPhone(tg) {
      if (!tg.requestContact || !tg.isVersionAtLeast || !tg.isVersionAtLeast("6.9")) return;
      try {
        if (sessionStorage.getItem("tg_phone_asked")) return;
        sessionStorage.setItem("tg_phone_asked", "1");
      } catch {
        /* sessionStorage yo'q */
      }
      tg.requestContact(async (shared, res) => {
        if (!shared) return;
        // Imzolangan javob bo'lmasa (eski Telegram) — kontakt botga ham boradi va bot uni profilga yozadi
        if (!res || !res.response) return setTimeout(() => window.location.reload(), 1500);
        const r = await postJSON(AUTH_STATE.urls.telegramContact, { response: res.response });
        if (!r.ok) {
          const e = r.data?.errors || {};
          Alpine.store("toast").show(e.phone || e.form || t("Something went wrong. Please try again."));
          return;
        }
        if (r.data.reload) return window.location.reload();
        this.user = r.data.user;
        const checkout = Alpine.store("checkout");
        if (checkout && !checkout.phone) checkout.phone = r.data.user.phone;
      });
    },
    get role() {
      return this.user ? ROLES[this.user.role] : null;
    },
    openModal(view = "login") {
      if (this.user && view !== "welcome") return this.goToPanel();
      // Eski havolalar (#signup, "Ro'yxatdan o'tish") — mijoz kirishiga (telefon + SMS)
      this.view = ["login", "staff", "welcome"].includes(view) ? view : "login";
      this.modal = true;
    },
    closeModal() {
      this.modal = false;
      if (location.hash === "#login" || location.hash === "#signup") {
        try {
          history.replaceState(null, "", location.pathname + location.search);
        } catch {
          /* ba'zi muhitlarda ruxsat yo'q */
        }
      }
    },
    /** Muvaffaqiyatli kirishdan keyin (server javobi). */
    setUser(user, { redirect = null } = {}) {
      this.user = user;
      this.panelUrl = redirect;
    },
    async logout() {
      // 1) Oxirgi savatcha o'zgarishi serverga yetib borsin (qayta kirganda yuklanadi)
      await Alpine.store("checkout")?.flushCartSync();
      // 2) Ekrandagi savatcha darhol bo'shaydi (soni 0), brauzerdagi shaxsiy ma'lumotlar o'chiriladi
      Alpine.store("cart").reset();
      try {
        [...LEGACY_CART_KEYS, "pizzashop_checkout_v1"].forEach((k) => localStorage.removeItem(k));
      } catch {
        /* localStorage yo'q */
      }
      await postJSON(AUTH_STATE.urls.logout, {});
      await clearPrivatePageCache();
      window.location.href = document.querySelector("header a[href$='#home']")?.href.split("#")[0] || "/";
    },
    goToPanel() {
      if (!this.user) return;
      if (this.panelUrl) {
        window.location.href = this.panelUrl;
        return;
      }
      if (this.user.role === "customer") {
        const menu = document.getElementById("menu");
        if (!menu) {
          window.location.href = "/#menu";
          return;
        }
        menu.scrollIntoView({ behavior: "smooth" });
        Alpine.store("toast").show(tf("Cashback balance: %s so'm", formatSum(this.user.bonus || 0)));
      } else if (ROLES[this.user.role]) {
        window.location.href = ROLES[this.user.role].path;
      }
    },
  });

  /* ---------------- Kirish oynasi: "Mijoz kirishi" (telefon + SMS) va "Xodimlar kirishi" (login + parol) ----------------
   * Mijoz: 1) telefon → /auth/phone/start/ (SMS kod; javobda mode: login | register)
   *        2) login    → faqat SMS kod → /auth/phone/verify/ → profil
   *        3) register → jinsi, ismi, tug'ilgan sana, telefon, SMS kod → /auth/phone/verify/ → yangi profil
   * Limit: raqamga soatiga 3 ta SMS (server 429 + "So'rovlar limiti tugadi" qaytaradi).
   * SMS_TEST_MODE: server javobidagi debugCode oyna tepasida "[TEST] SMS kodingiz: XXXX" bo'lib ko'rinadi.
   */
  /** "+998 90 123 45 67" ko'rinishiga keltiradi (yozish davomida). */
  function maskPhone(value) {
    let d = String(value || "").replace(/\D/g, "");
    if (d.startsWith("998")) d = d.slice(3);
    d = d.slice(0, 9);
    const parts = [d.slice(0, 2), d.slice(2, 5), d.slice(5, 7), d.slice(7, 9)].filter(Boolean);
    return "+998 " + parts.join(" ");
  }
  window.maskPhone = maskPhone;

  /** Kabinet: telefon raqamni o'zgartirish (yangi raqamga SMS kod). */
  Alpine.data("phoneChange", (current, urls) => ({
    current,
    step: "idle",
    phone: "",
    code: "",
    debugCode: "",
    errors: {},
    loading: false,
    start() {
      this.step = "phone";
      this.phone = "+998 ";
      this.$nextTick(() => this.$refs.phone.focus());
    },
    cancel() {
      Object.assign(this, { step: "idle", phone: "", code: "", debugCode: "", errors: {} });
    },
    async send() {
      this.errors = {};
      if (this.phone.replace(/\D/g, "").length !== 12) {
        this.errors.phone = t("Use the format +998 90 123 45 67");
        return;
      }
      this.loading = true;
      const res = await postJSON(urls.send, { phone: this.phone });
      this.loading = false;
      if (!res.ok) return (this.errors = res.data?.errors || { form: t("Something went wrong. Please try again.") });
      this.debugCode = res.data.debugCode || "";
      this.step = "code";
      this.$nextTick(() => this.$refs.code.focus());
    },
    async verify() {
      this.errors = {};
      if (!/^\d{4}$/.test(this.code)) {
        this.errors.code = t("Enter the 4-digit code from the SMS");
        return;
      }
      this.loading = true;
      const res = await postJSON(urls.verify, { phone: this.phone, code: this.code });
      this.loading = false;
      if (!res.ok) return (this.errors = res.data?.errors || { form: t("Something went wrong. Please try again.") });
      this.current = res.data.phone;
      if (Alpine.store("auth").user) Alpine.store("auth").user.phone = res.data.phone;
      this.cancel();
      Alpine.store("toast").show(t("Phone number updated"));
    },
  }));

  const emptyCustomer = () => ({ step: "phone", phone: "", code: "", name: "", gender: "", birthDate: "", recycled: false });

  Alpine.data("authModal", () => ({
    cust: emptyCustomer(),
    staff: { login: "", password: "" },
    errors: {},
    loading: false,
    showPassword: false,
    debugCode: "",
    resendIn: 0,
    _resendTimer: null,
    redirectProgress: 0,
    _redirectTimer: null,
    today: new Date().toISOString().slice(0, 10),
    titles: { login: t("Customer login"), staff: t("Staff login"), welcome: t("Welcome") },

    init() {
      this.$watch("$store.auth.modal", (open) => {
        document.body.style.overflow = open ? "hidden" : "";
        if (open) this.focusFirst();
      });
      this.$watch("$store.auth.view", () => this.focusFirst());
      this.$watch("cust.step", () => this.focusFirst());
    },
    get view() {
      return this.$store.auth.view;
    },
    maskPhone,
    focusFirst() {
      this.$nextTick(() => {
        const ref =
          this.view === "staff" ? "staffFirst"
          : this.view === "login" ? { phone: "loginFirst", code: "codeFirst", register: "signupFirst" }[this.cust.step]
          : null;
        if (ref && this.$refs[ref]) setTimeout(() => this.$refs[ref].focus({ preventScroll: true }), 60);
      });
    },
    go(view) {
      this.errors = {};
      this.showPassword = false;
      this.loading = false;
      this.$store.auth.view = view;
    },
    close() {
      if (!this.$store.auth.modal) return;
      clearTimeout(this._redirectTimer);
      this.redirectProgress = 0;
      this.$store.auth.closeModal();
      if (this.view === "welcome") setTimeout(() => this.go("login"), 250);
    },
    /** Kirish muvaffaqiyatli: xodim — o'z paneliga, mijoz — sahifa yangilanadi (yangi sessiya, savatcha serverdan). */
    finish(user, { redirect = null } = {}) {
      this.$store.auth.setUser(user, { redirect });
      this.staff = { login: "", password: "" };
      this.cust = emptyCustomer();
      this.debugCode = "";
      if (redirect && user && user.role !== "customer") {
        window.location.href = redirect;
        return;
      }
      try {
        sessionStorage.setItem(WELCOME_KEY, "1");
      } catch {
        /* sessionStorage yo'q */
      }
      window.location.reload();
    },
    showErrors(data) {
      this.errors = data?.errors || { form: t("Something went wrong. Please try again.") };
    },
    startTimer(seconds) {
      clearInterval(this._resendTimer);
      this.resendIn = seconds || 0;
      if (this.resendIn <= 0) return;
      this._resendTimer = setInterval(() => {
        this.resendIn -= 1;
        if (this.resendIn <= 0) clearInterval(this._resendTimer);
      }, 1000);
    },

    // --- Mijoz: "Telegram orqali kirish" — botda raqam ulashiladi, sayt har 2 s da tekshiradi va o'zi kiradi ---
    tg: { waiting: false, url: "", _poll: null, _until: 0 },
    async telegramLogin() {
      this.errors = {};
      // Oyna bosish paytida ochiladi (aks holda brauzer bloklaydi), havola esa keyin qo'yiladi
      const win = window.Telegram?.WebApp?.initData ? null : window.open("", "_blank");
      this.loading = true;
      const res = await postJSON(AUTH_STATE.urls.telegramLinkStart, {});
      this.loading = false;
      if (!res.ok) {
        win?.close();
        return this.showErrors(res.data);
      }
      this.tg.url = res.data.url;
      if (win) win.location.href = res.data.url;
      else if (window.Telegram?.WebApp?.openTelegramLink) window.Telegram.WebApp.openTelegramLink(res.data.url);
      else location.href = res.data.url;
      this.tg.waiting = true;
      this.tg._until = Date.now() + (res.data.expiresIn || 600) * 1000;
      clearInterval(this.tg._poll);
      this.tg._poll = setInterval(() => this.pollTelegram(), 2000);
    },
    async pollTelegram() {
      if (!this.tg.waiting) return clearInterval(this.tg._poll);
      if (Date.now() > this.tg._until) return this.cancelTelegram();
      if (document.hidden) return;
      const res = await fetch(AUTH_STATE.urls.telegramLinkPoll, { headers: { Accept: "application/json" }, credentials: "same-origin" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        this.cancelTelegram();
        return this.showErrors(data);
      }
      if (data.expired) return this.cancelTelegram();
      if (data.done) {
        this.cancelTelegram();
        this.finish(data.user, { redirect: data.redirect });
      }
    },
    cancelTelegram() {
      clearInterval(this.tg._poll);
      this.tg.waiting = false;
    },

    // --- Mijoz: 1-bosqich ---
    async submitPhone() {
      this.errors = {};
      const el = document.getElementById("cust-phone");
      if (el) this.cust.phone = maskPhone(el.value);
      const digits = this.cust.phone.replace(/\D/g, "");
      if (digits.length !== 12) {
        this.errors.phone = t("Use the format +998 90 123 45 67");
        return;
      }
      this.loading = true;
      const res = await postJSON(AUTH_STATE.urls.phoneStart, { phone: this.cust.phone });
      this.loading = false;
      if (!res.ok) {
        if (res.data?.resendIn) this.startTimer(res.data.resendIn);
        return this.showErrors(res.data);
      }
      this.debugCode = res.data.debugCode || "";
      this.cust.code = "";
      this.cust.recycled = !!res.data.recycled;
      this.cust.step = res.data.mode === "register" ? "register" : "code";
      this.startTimer(res.data.resendIn);
    },
    async resend() {
      this.errors = {};
      this.loading = true;
      const res = await postJSON(AUTH_STATE.urls.phoneStart, { phone: this.cust.phone });
      this.loading = false;
      if (!res.ok) {
        if (res.data?.resendIn) this.startTimer(res.data.resendIn);
        return this.showErrors(res.data);
      }
      this.debugCode = res.data.debugCode || "";
      this.startTimer(res.data.resendIn);
      Alpine.store("toast").show(t("A new code has been sent."));
    },
    backToPhone() {
      this.errors = {};
      this.debugCode = "";
      this.cust.code = "";
      this.cust.step = "phone";
    },

    // --- Mijoz: 2-bosqich (kod) va 3-bosqich (ro'yxatdan o'tish) ---
    async submitCode() {
      if (this.loading) return;
      this.errors = {};
      const c = this.cust;
      const register = c.step === "register";
      if (register) {
        if (!c.gender) this.errors.gender = t("Choose your gender");
        if (c.name.length < 2) this.errors.name = t("Enter your name");
        if (!c.birthDate) this.errors.birthDate = t("Enter your date of birth");
      }
      if (!/^\d{4}$/.test(c.code)) this.errors.code = t("Enter the 4-digit code from the SMS");
      if (Object.keys(this.errors).length) return;

      this.loading = true;
      const body = { phone: c.phone, code: c.code, next: AUTH_STATE.next };
      if (register) Object.assign(body, { name: c.name, gender: c.gender, birthDate: c.birthDate });
      const res = await postJSON(AUTH_STATE.urls.phoneVerify, body);
      this.loading = false;
      if (!res.ok) return this.showErrors(res.data);
      this.finish(res.data.user, { redirect: res.data.redirect });
    },

    // --- Xodimlar ---
    async submitStaff() {
      this.errors = {};
      const idEl = document.getElementById("staff-login");
      const pwEl = document.getElementById("staff-password");
      if (idEl) this.staff.login = idEl.value.trim();
      if (pwEl) this.staff.password = pwEl.value;
      if (!this.staff.login) this.errors.identifier = t("Enter your login");
      if (!this.staff.password) this.errors.password = t("Enter your password");
      if (Object.keys(this.errors).length) return;

      this.loading = true;
      const res = await postJSON(AUTH_STATE.urls.login, {
        identifier: this.staff.login, password: this.staff.password, remember: true, staff: true, next: AUTH_STATE.next,
      });
      this.loading = false;
      if (!res.ok) return this.showErrors(res.data);
      this.finish(res.data.user, { redirect: res.data.redirect });
    },
  }));
  /* ---------------- Checkout: buyurtma turi, manzil (xarita), promokod, keshbek, to'lov ----------------
   * Narx brauzerda darhol hisoblanadi (#checkout-config: tariflar, chegirmalar, Baxtli soatlar),
   * live rejimda esa server (/api/checkout/quote/) qayta hisoblaydi — ko'rsatiladigan summa serverniki.
   * Buyurtma berilganda narx baribir serverda bazadagi narxlar bo'yicha hisoblanadi.
   */
  const CFG = (() => {
    try {
      return JSON.parse(document.getElementById("checkout-config").textContent) || {};
    } catch {
      return {};
    }
  })();
  const CHECKOUT_KEY = "pizzashop_checkout_v1";
  const ROAD_FACTOR = 1.3; // apps/core/geo.py bilan bir xil
  const WEEKDAYS = { Mon: 0, Tue: 1, Wed: 2, Thu: 3, Fri: 4, Sat: 5, Sun: 6 };

  /** Ko'p filial: mijoz nuqtasiga eng yaqin faol filial (server ham xuddi shunday tanlaydi). */
  function nearestBranch(point) {
    const list = CFG.branches || [];
    if (!point || !list.length) return CFG.restaurant || null;
    return list.reduce((best, b) => (roadKm(b, point) < roadKm(best, point) ? b : best), list[0]);
  }
  function roadKm(a, b) {
    const R = 6371.0088;
    const rad = (d) => (d * Math.PI) / 180;
    const dLat = rad(b.lat - a.lat);
    const dLng = rad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return Math.round(2 * R * Math.asin(Math.sqrt(h)) * ROAD_FACTOR * 100) / 100;
  }

  /** Nuqta ko'pburchak ichidami (apps/orders/models.py → DeliveryZone.contains bilan bir xil). */
  function pointInPolygon(lat, lng, poly) {
    if (!poly || poly.length < 3) return false;
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [yi, xi] = poly[i];
      const [yj, xj] = poly[j];
      if (yi > lat !== yj > lat && lng < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  /** Yetkazish qoidasi: zonalar sozlangan bo'lsa — hudud narxi, aks holda masofa tarifi. Yetkazilmasa — null. */
  function deliveryRule(point, km) {
    if (!point) return null;
    const zones = CFG.zones || [];
    if (zones.length) {
      const z = zones.find((x) => pointInPolygon(point.lat, point.lng, x.polygon));
      return z ? { price: z.price, minutes: z.minutes, freeFrom: z.freeFrom ?? CFG.freeDeliveryFrom, zone: z.name } : null;
    }
    if (km === null || km > CFG.maxDistanceKm) return null;
    const t = (CFG.tariffs || []).find((x) => km <= x.km);
    return t ? { price: t.price, minutes: t.minutes, freeFrom: CFG.freeDeliveryFrom, zone: null } : null;
  }

  /** Toshkent vaqti: { date: "2026-12-03", weekday: 0..6 (dushanba=0), minutes } */
  function tashkentNow(d = new Date()) {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Tashkent", year: "numeric", month: "2-digit", day: "2-digit",
        weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      }).formatToParts(d).map((p) => [p.type, p.value])
    );
    return {
      date: `${parts.year}-${parts.month}-${parts.day}`,
      weekday: WEEKDAYS[parts.weekday],
      minutes: Number(parts.hour) * 60 + Number(parts.minute),
    };
  }
  const hm = (s) => s.split(":").reduce((h, m) => Number(h) * 60 + Number(m));
  /** Date → "2026-12-06T10:30" (Toshkent vaqti, datetime-local uchun) */
  function tashkentLocal(d) {
    const p = Object.fromEntries(
      new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Tashkent", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      }).formatToParts(d).map((x) => [x.type, x.value])
    );
    return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
  }

  /** HappyHour.is_running() ning JS nusxasi (faqat ko'rsatish uchun). */
  function happyHourRunning(h, orderType, now = tashkentNow()) {
    if (orderType && h.orderTypes.length && !h.orderTypes.includes(orderType)) return false;
    const dayOk = (date, weekday) =>
      (!h.startsOn || date >= h.startsOn) && (!h.endsOn || date <= h.endsOn) && (!h.weekdays.length || h.weekdays.includes(weekday));
    const [s, e, t] = [hm(h.start), hm(h.end), now.minutes];
    if (s <= e) return t >= s && t < e && dayOk(now.date, now.weekday);
    if (t >= s) return dayOk(now.date, now.weekday);
    if (t < e) {
      const y = new Date(Date.parse(now.date + "T12:00:00Z") - 86400000).toISOString().slice(0, 10);
      return dayOk(y, (now.weekday + 6) % 7);
    }
    return false;
  }

  Alpine.store("checkout", {
    cfg: CFG,
    orderType: "delivery", // delivery | pickup | table
    location: null, // { lat, lng, address }
    addressDetails: "",
    name: "",
    phone: "",
    comment: "",
    payment: "cash",
    branchId: null, // olib ketish / stol: tanlangan filial (yetkazishda — eng yaqini avtomatik)
    promoInput: "",
    promoCode: "", // qo'llangan promokod
    useBonus: false,
    table: { number: null, guests: 2, time: "" },
    preorder: false, // oldindan buyurtma (yetkazish / olib ketish)
    scheduledAt: "", // "2026-12-06T10:30" (Toshkent vaqti)
    freePizzaId: null, // "har 5-buyurtmada bepul pitsa" — tanlangan pitsa
    loyalty: null, // serverdan: { every, delivered, progress, left, available }
    mapOpen: false,
    server: null, // serverdan kelgan oxirgi hisob
    serverKey: "",
    errors: {},
    loading: false,
    // Telefonni SMS kod bilan tasdiqlash (server "needOtp" qaytarsa ochiladi)
    otp: { open: false, code: "", phone: "", message: "", error: "", sending: false, verifying: false, resendIn: 0, _timer: null },
    placed: null, // muvaffaqiyatli buyurtma
    now: new Date(),
    _quoteTimer: null,
    _syncTimer: null,

    init() {
      try {
        const saved = JSON.parse(localStorage.getItem(CHECKOUT_KEY)) || {};
        ["orderType", "location", "addressDetails", "name", "phone", "payment"].forEach((k) => {
          if (saved[k] !== undefined && saved[k] !== null) this[k] = saved[k];
        });
      } catch {
        /* bo'sh */
      }
      // Kirgan mijoz (masalan Telegram orqali): ism va telefon profildan olinadi
      const u = AUTH_STATE.user;
      if (u) {
        if (!this.phone && u.phone) this.phone = u.phone;
        if (!this.name && u.name) this.name = u.name;
      }
      setInterval(() => (this.now = new Date()), 60_000); // Baxtli soatlar boshlanishi/tugashi
    },
    persist() {
      const { orderType, location, addressDetails, name, phone, payment } = this;
      try {
        localStorage.setItem(CHECKOUT_KEY, JSON.stringify({ orderType, location, addressDetails, name, phone, payment }));
      } catch {
        /* private window */
      }
    },
    get live() {
      return !!CFG.urls;
    },
    /** Hozir ochiqmi (Toshkent vaqti) — yopiq bo'lsa faqat oldindan buyurtma. */
    get isOpenNow() {
      void this.now;
      if (CFG.acceptOrders === false || !CFG.opening) return CFG.acceptOrders !== false;
      const [o, c, m] = [hm(CFG.opening), hm(CFG.closing), tashkentNow(this.now).minutes];
      if (o === c) return true; // 24/7
      return o < c ? m >= o && m < c : m >= o || m < c;
    },
    get isPreorder() {
      return this.orderType !== "table" && (this.preorder || !this.isOpenNow);
    },
    /** datetime-local uchun chegaralar (Toshkent vaqti). */
    get preorderMin() {
      return tashkentLocal(new Date(this.now.getTime() + (CFG.preorderMinMinutes || 30) * 60000));
    },
    get preorderMax() {
      return tashkentLocal(new Date(this.now.getTime() + (CFG.preorderDays || 2) * 86400000));
    },
    get giftPizza() {
      return (CFG.giftPizzas || []).find((p) => p.id === this.freePizzaId) || null;
    },
    chooseGift(id) {
      this.freePizzaId = this.freePizzaId === id ? null : id;
      delete this.errors.freePizza;
      this.refresh();
    },
    get user() {
      return Alpine.store("auth").user;
    },
    /** "Bunga qo'shing": savatchada hali yo'q ichimlik / sous / desertlar (4 tagacha). */
    get upsell() {
      const inCart = new Set(Alpine.store("cart").items.map((i) => i.productId));
      return (CFG.upsell || []).filter((u) => !inCart.has(u.productId)).slice(0, 4);
    },
    setType(type) {
      this.orderType = type;
      this.errors = {};
      this.persist();
      this.refresh();
    },
    /* ---- Filial stop-listi (menejer qo'lda yoki masalliq tugagani uchun) — oldindan ogohlantirish ---- */
    /** Buyurtma qaysi filialdan: yetkazishda — manzilga eng yaqini, olib ketish / stolda — tanlangani. Noma'lum — null. */
    get currentBranch() {
      if (this.orderType === "delivery") {
        const b = this.location ? nearestBranch(this.location) : null;
        return b && b.id ? b : null;
      }
      return this.branchId ? (CFG.branches || []).find((b) => b.id === this.branchId) || null : null;
    },
    isStoppedHere(productId) {
      const b = this.currentBranch;
      return !!(b && productId && (CFG.branchStops?.[b.id] || []).includes(productId));
    },
    itemStopped(item) {
      return this.isStoppedHere(item.productId) || (!!item.halfProductId && this.isStoppedHere(item.halfProductId));
    },
    get stoppedItems() {
      return Alpine.store("cart").items.filter((i) => this.itemStopped(i));
    },
    setLocation(loc) {
      this.location = loc;
      delete this.errors.location;
      this.persist();
      this.refresh();
    },

    /* ---- Brauzerdagi taxminiy hisob ---- */
    get happyHour() {
      void this.now;
      // Filialga bog'langan Baxtli soatlar faqat o'sha filial buyurtmalariga (yakuniy hisob — serverda)
      const branchId = this.orderType === "delivery"
        ? (this.location ? nearestBranch(this.location)?.id : null)
        : this.branchId || (CFG.branches?.[0]?.id ?? null);
      const running = (CFG.happyHours || []).filter(
        (h) => (!h.branchId || h.branchId === branchId) && happyHourRunning(h, this.orderType)
      );
      return running.sort((a, b) => b.percent - a.percent)[0] || null;
    },
    /** Hozir ishlayotgan (istalgan buyurtma turi uchun) — savatchadagi banner. */
    get happyHourBanner() {
      void this.now;
      return (CFG.happyHours || []).filter((h) => happyHourRunning(h, null)).sort((a, b) => b.percent - a.percent)[0] || null;
    },
    get distanceKm() {
      const origin = nearestBranch(this.location);
      return this.location && origin ? roadKm(origin, this.location) : null;
    },
    get tariff() {
      return deliveryRule(this.location, this.distanceKm);
    },
    get local() {
      const subtotal = Alpine.store("cart").total;
      const cands = [];
      if (this.orderType === "pickup" && CFG.takeawayPercent) {
        cands.push({ p: CFG.takeawayPercent, kind: "takeaway", note: tf("Takeaway discount −%s%", CFG.takeawayPercent) });
      }
      const hh = this.happyHour;
      if (hh) cands.push({ p: hh.percent, kind: "happy_hour", note: tf("Happy hours: %s −%s%", hh.title, hh.percent) });
      cands.forEach((c) => (c.amount = Math.round((subtotal * c.p) / 100)));
      if (CFG.twoPlusOne) {
        // 2+1: har 3 ta pitsadan eng arzoni bepul (server bilan bir xil: apps/orders/services.py → two_plus_one_discount)
        const prices = Alpine.store("cart").items.filter((i) => i.isPizza).flatMap((i) => Array(i.qty).fill(i.basePrice ?? i.unitPrice)).sort((a, b) => b - a);
        const amount = prices.filter((_, idx) => idx % 3 === 2).reduce((s, x) => s + x, 0);
        if (amount) cands.push({ amount, kind: "2plus1", note: t("Promotion 2+1: every 3rd pizza is free") });
      }
      const best = cands.sort((a, b) => b.amount - a.amount)[0];
      const autoDiscount = best ? Math.min(best.amount, subtotal) : 0;
      const base = subtotal - autoDiscount;
      let deliveryPrice = 0;
      const errors = {};
      if (this.orderType === "delivery") {
        if (!this.location) errors.location = t("Choose the delivery location on the map");
        else if (!this.tariff) {
          errors.location = (CFG.zones || []).length
            ? t("Sorry, this address is outside our delivery zones. Choose another address or takeaway.")
            : tf("Sorry, we do not deliver this far (%s km). Choose a closer address or takeaway.", this.distanceKm);
        } else deliveryPrice = this.tariff.freeFrom && base >= this.tariff.freeFrom ? 0 : this.tariff.price;
      }
      const balance = this.user?.bonus || 0;
      const bonusMax = Math.max(Math.floor(Math.min(balance, ((base + deliveryPrice) * (CFG.maxBonusPercent || 0)) / 100)), 0);
      const bonusUsed = this.useBonus ? bonusMax : 0;
      return {
        subtotal, autoDiscount, autoDiscountNote: best?.note || "", autoDiscountKind: best?.kind || "",
        promoDiscount: 0, promo: null, deliveryPrice, distanceKm: this.distanceKm, deliveryMinutes: this.tariff?.minutes || null,
        bonusBalance: balance, bonusMax, bonusUsed, total: Math.max(base + deliveryPrice - bonusUsed, 0), errors,
        zone: this.tariff?.zone || null, freeDeliveryFrom: this.tariff?.freeFrom || 0,
      };
    },
    /** Ko'rsatiladigan hisob: serverniki (agar shu ma'lumotlar uchun bo'lsa), aks holda brauzerniki. */
    get summary() {
      return this.server && this.serverKey === this.quoteKey ? this.server : this.local;
    },

    /* ---- Server hisobi ---- */
    payload() {
      return {
        items: Alpine.store("cart").items.map(({ productId, sizeId, ingredientIds, qty, halfProductId, dough }) => ({
          productId, sizeId, ingredientIds, qty, halfProductId: halfProductId || null, dough: dough || "",
        })),
        orderType: this.orderType,
        location: this.orderType === "delivery" ? this.location : null,
        branchId: this.orderType === "delivery" ? null : this.branchId || (CFG.branches?.[0]?.id ?? null),
        // Vaqt: server shu vaqtda filial ochiqmi tekshiradi (yopiq bo'lsa — ochiq filialni tavsiya qiladi)
        table: this.orderType === "table" ? { time: this.table.time } : null,
        scheduledAt: this.orderType !== "table" && this.isPreorder ? this.scheduledAt : null,
        promoCode: this.promoCode,
        useBonus: this.useBonus,
        freePizza: this.freePizzaId ? { productId: this.freePizzaId } : null,
      };
    },
    get quoteKey() {
      void this.now;
      return JSON.stringify([this.payload(), this.happyHour?.id || null]);
    },
    refresh() {
      if (!this.live || !Alpine.store("cart").items.length) return;
      clearTimeout(this._quoteTimer);
      this._quoteTimer = setTimeout(() => this.fetchQuote(), 350);
    },
    async fetchQuote() {
      const key = this.quoteKey;
      const res = await postJSON(CFG.urls.quote, this.payload());
      if (res.ok) {
        this.server = res.data.quote;
        this.serverKey = key;
        this.loyalty = res.data.quote.loyalty;
        if (res.data.quote.errors.freePizza) {
          this.errors.freePizza = res.data.quote.errors.freePizza;
          this.freePizzaId = null;
        }
        if (res.data.quote.errors.promoCode) {
          this.errors.promoCode = res.data.quote.errors.promoCode;
          this.promoCode = ""; // xato promokod hisobga olinmaydi
          this.refresh();
        }
      } else if (res.data?.errors) {
        this.errors = { ...this.errors, ...res.data.errors };
      }
    },
    cartChanged() {
      this.refresh();
      // Shaxsiy savatcha serverda (mijoz ID siga bog'langan): boshqa qurilmada / qayta kirganda shu yerdan yuklanadi
      if (!this.live || !Alpine.store("cart").owner) return;
      clearTimeout(this._syncTimer);
      this._syncDirty = true;
      this._syncTimer = setTimeout(() => this.flushCartSync(), 400);
    },
    /** Kutib turgan o'zgarishni darhol yuboradi (chiqish, sahifa yopilishi). keepalive — sahifa yopilsa ham yetadi. */
    flushCartSync() {
      clearTimeout(this._syncTimer);
      if (!this._syncDirty || !this.live || !Alpine.store("cart").owner) return Promise.resolve();
      this._syncDirty = false;
      return fetch(CFG.urls.cartSync, {
        method: "POST",
        credentials: "same-origin",
        keepalive: true,
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
        body: JSON.stringify({ items: this.payload().items }),
      }).catch(() => (this._syncDirty = true));
    },
    applyPromo() {
      delete this.errors.promoCode;
      const code = this.promoInput.trim().toUpperCase();
      if (!code) return;
      this.promoCode = code;
      this.fetchQuote();
    },
    /** Tanlangan filial yopiq — server tavsiya qilgan ochiq filialga o'tish */
    useSuggestedBranch() {
      const b = this.server?.suggestedBranch;
      if (!b) return;
      this.branchId = b.id;
      delete this.errors.branch;
      delete this.errors.form;
      this.refresh();
    },
    removePromo() {
      this.promoCode = "";
      this.promoInput = "";
      this.refresh();
    },
    toggleBonus() {
      if (!this.user) return Alpine.store("auth").openModal("login");
      this.useBonus = !this.useBonus;
      this.refresh();
    },

    /* ---- Buyurtma berish ---- */
    validate() {
      const e = { ...this.summary.errors };
      delete e.promoCode;
      const phone = this.phone.replace(/[\s()-]/g, "");
      if (!/^\+?(998)?\d{9}$/.test(phone)) e.phone = t("Use the format +998 90 123 45 67");
      if (!this.user && this.name.trim().length < 2) e.name = t("Enter your name");
      if (this.orderType === "table") {
        if (!this.table.number) e.table = t("Choose a table");
        if (!this.table.time) e.tableTime = t("Choose your arrival time");
      } else if (this.isPreorder && !this.scheduledAt) {
        e.scheduledAt = t("Choose the date and time for your pre-order");
      }
      return e;
    },
    async submit() {
      if (!Alpine.store("cart").canUse) {
        Alpine.store("cart").open = false;
        return Alpine.store("auth").openModal("login");
      }
      this.errors = this.validate();
      if (Object.keys(this.errors).length) return;
      this.persist();
      this.loading = true;
      const res = await postJSON(CFG.urls.place, {
        ...this.payload(),
        name: this.name,
        phone: this.phone,
        comment: this.comment,
        payment: this.payment,
        addressDetails: this.addressDetails,
        table: this.orderType === "table" ? this.table : null,
        scheduledAt: this.isPreorder ? this.scheduledAt : null,
      });
      this.loading = false;
      if (!res.ok && res.data?.needLogin) {
        Alpine.store("cart").open = false;
        Alpine.store("auth").openModal("login");
        Alpine.store("toast").show(res.data.errors?.form || t("Log in or sign up to place an order."));
        return;
      }
      if (!res.ok && res.data?.needOtp) {
        // Telefon hali tasdiqlanmagan: SMS kod yuboriladi, tasdiqlangach buyurtma avtomatik qayta yuboriladi
        this.openOtp();
        return;
      }
      if (!res.ok) {
        this.errors = res.data?.errors || { form: t("Something went wrong. Please try again.") };
        return;
      }
      if (this.user && res.data.bonus !== null) this.user.bonus = res.data.bonus;
      const payUrl = res.data.order?.payUrl;
      this.finish(res.data.order, res.data.message);
      // Karta / Click: filial kartasi raqami va Click havolasi ko'rsatiladigan to'lov sahifasiga
      if (payUrl) window.location.href = payUrl;
    },
    /* ---- SMS kod (OTP) ---- */
    openOtp() {
      this.otp.open = true;
      this.otp.code = "";
      this.otp.error = "";
      if (this.otp.phone !== this.phone || this.otp.resendIn <= 0) this.sendOtp();
    },
    phoneChanged() {
      delete this.errors.phone;
      if (this.otp.open && this.otp.phone !== this.phone) {
        this.otp.open = false;
        this.otp.code = "";
      }
    },
    async sendOtp() {
      if (this.otp.sending) return;
      this.otp.sending = true;
      this.otp.error = "";
      const res = await postJSON(CFG.urls.otpSend, { phone: this.phone });
      this.otp.sending = false;
      if (res.ok && res.data.verified) {
        this.otp.open = false;
        return this.submit();
      }
      this.otp.phone = this.phone;
      if (res.data?.resendIn) this.startOtpTimer(res.data.resendIn);
      if (!res.ok) {
        const e = res.data?.errors || {};
        if (e.phone) {
          this.otp.open = false;
          this.errors.phone = e.phone;
        }
        this.otp.error = e.otp || e.form || "";
        return;
      }
      this.otp.message = res.data.message;
      if (res.data.debugCode) {
        // Lokal ishlab chiqish (SMS_BACKEND=console): SMS o'rniga kod shu yerda ko'rinadi
        this.otp.code = res.data.debugCode;
        Alpine.store("toast").show(tf("Test mode: SMS code %s", res.data.debugCode));
      }
    },
    startOtpTimer(seconds) {
      clearInterval(this.otp._timer);
      this.otp.resendIn = seconds;
      this.otp._timer = setInterval(() => {
        this.otp.resendIn -= 1;
        if (this.otp.resendIn <= 0) clearInterval(this.otp._timer);
      }, 1000);
    },
    async verifyOtp() {
      const code = this.otp.code.replace(/\D/g, "");
      if (code.length < 4 || this.otp.verifying) return;
      this.otp.verifying = true;
      this.otp.error = "";
      const res = await postJSON(CFG.urls.otpVerify, { phone: this.phone, code });
      this.otp.verifying = false;
      if (!res.ok) {
        this.otp.error = res.data?.errors?.otp || res.data?.errors?.form || t("Something went wrong. Please try again.");
        return;
      }
      this.otp.open = false;
      this.otp.code = "";
      if (this.user && this.user.phone === res.data.phone) this.user.phoneVerified = true;
      this.submit();
    },
    finish(order, message) {
      this.placed = { ...order, message, orderType: this.orderType };
      Alpine.store("cart").clear();
      this.promoCode = this.promoInput = this.comment = "";
      this.useBonus = false;
      this.server = null;
      this.table = { number: null, guests: 2, time: "" };
      this.preorder = false;
      this.scheduledAt = "";
      this.freePizzaId = null;
    },
    closeSuccess() {
      this.placed = null;
      Alpine.store("cart").open = false;
    },
    /** datetime-local uchun min qiymat (hozir, mahalliy vaqt) */
    get minDateTime() {
      const d = new Date(this.now.getTime() - this.now.getTimezoneOffset() * 60000);
      return d.toISOString().slice(0, 16);
    },
  });

  /* ---------------- ✨ AI tavsiya (apps/catalog/recommend.py) ----------------
   * Bosh sahifada server birinchi tavsiyani beradi; mijoz kirsa / chiqsa (shu jumladan Telegram Web App) —
   * yangisi so'raladi. Savatchada (lazy) — savatcha birinchi ochilganda.
   */
  Alpine.data("aiRecommendation", (initialId = null, lazy = false) => ({
    rec: initialId && document.getElementById(initialId) ? JSON.parse(document.getElementById(initialId).textContent) : null,
    loading: false,
    added: false,
    _loaded: false,
    init() {
      this._loaded = !!this.rec;
      this.$watch("$store.auth.user", () => this.load(true));
      if (lazy) this.$watch("$store.cart.open", (open) => open && !this._loaded && this.load());
      else if (!this.rec) this.load();
    },
    async load(force = false) {
      if (!CFG.urls?.recommendation || (this.loading && !force)) return;
      this.loading = true;
      try {
        const res = await fetch(CFG.urls.recommendation, { headers: { Accept: "application/json" }, credentials: "same-origin" });
        if (res.ok) this.rec = (await res.json()).recommendation;
        this._loaded = true;
      } catch {
        /* tarmoq yo'q — eski tavsiya qoladi */
      } finally {
        this.loading = false;
      }
    },
    get inCart() {
      return !!this.rec && Alpine.store("cart").items.some((i) => i.productId === this.rec.productId);
    },
    add() {
      if (!this.rec?.cartItem) return;
      Alpine.store("cart").add({ ...this.rec.cartItem, qty: 1 });
      this.added = true;
      setTimeout(() => (this.added = false), 1500);
    },
  }));

  /* ---------------- Tadbirlar: "More" oynasi va ariza formasi (→ bazaga va Telegram admin guruhiga) ---------------- */
  Alpine.data("eventModal", (url) => ({
    ev: null,
    f: { name: "", phone: "", people: 1, comment: "" },
    errors: {},
    loading: false,
    sent: false,
    openEvent(ds) {
      this.ev = { ...ds };
      this.sent = false;
      this.errors = {};
      const u = AUTH_STATE.user;
      if (u && !this.f.name) this.f.name = u.name || "";
      if (u && !this.f.phone) this.f.phone = u.phone || "";
    },
    close() {
      this.ev = null;
    },
    async submit() {
      this.errors = {};
      if (!this.f.name.trim()) this.errors.name = t("Enter your name");
      if (this.f.phone.replace(/\D/g, "").length < 9) this.errors.phone = t("Use the format +998 90 123 45 67");
      if (Object.keys(this.errors).length) return;
      this.loading = true;
      const res = await postJSON(url, { event: Number(this.ev.id), ...this.f });
      this.loading = false;
      if (!res.ok) return (this.errors = res.data?.errors || { form: t("Something went wrong. Please try again.") });
      this.sent = true;
      this.f.comment = "";
    },
  }));

  /* ---------------- Jonli buyurtma kuzatuvi (Yandex Eats uslubida progress-bar) ----------------
   * Faol buyurtma har 5 soniyada serverdan so'raladi (sahifa yashirin bo'lsa — to'xtaydi).
   */
  // Har sahifa pastidagi ochiq buyurtma paneli: holatini 30 s da yangilaydi, yopilsa (yetkazildi/bekor) yashiradi
  Alpine.data("activeOrder", (url) => ({
    active: true,
    label: "",
    _timer: null,
    init() {
      this.label = this.$el.querySelector("[x-text]")?.textContent.trim() || "";
      const tick = async () => {
        if (document.hidden) return;
        try {
          const res = await fetch(url, { headers: { Accept: "application/json" } });
          if (!res.ok) return;
          const o = (await res.json()).order;
          this.label = o.statusLabel;
          this.active = o.active;
          if (!o.active) clearInterval(this._timer);
        } catch (e) { /* tarmoq uzilsa — keyingi safar */ }
      };
      this._timer = setInterval(tick, 30000);
    },
    destroy() { clearInterval(this._timer); },
  }));

  Alpine.data("orderTracker", (initial) => ({
    o: initial,
    _timer: null,
    busy: false,
    cancelOpen: false,
    cancelReason: "",
    cancelReasons: [t("Changed my mind"), t("Ordered by mistake"), t("Delivery takes too long"), t("Want to change the order")],
    rate: { rating: 0, courier: 0, tags: [], comment: "" },
    // Kalitlar: apps.orders.models.OrderRating.TAGS
    rateTags: [
      { key: "tasty", label: t("Tasty"), good: true },
      { key: "hot", label: t("Arrived hot"), good: true },
      { key: "fast", label: t("Fast delivery"), good: true, courier: true },
      { key: "polite", label: t("Polite courier"), good: true, courier: true },
      { key: "cold", label: t("Arrived cold"), good: false },
      { key: "late", label: t("Late"), good: false, courier: true },
      { key: "wrong", label: t("Wrong order"), good: false },
      { key: "rude", label: t("Rude courier"), good: false, courier: true },
    ],
    toggleTag(key) {
      this.rate.tags = this.rate.tags.includes(key) ? this.rate.tags.filter((x) => x !== key) : [...this.rate.tags, key];
    },
    async cancel() {
      if (this.busy || !CFG.urls?.cancel) return;
      this.busy = true;
      const res = await postJSON(CFG.urls.cancel.replace("{id}", this.o.publicId), { reason: this.cancelReason });
      this.busy = false;
      if (!res.ok) return Alpine.store("toast").show(res.data?.errors?.form || t("Something went wrong. Please try again."));
      this.o = res.data.order;
      this.cancelOpen = false;
      clearInterval(this._timer);
      Alpine.store("toast").show(res.data.message);
    },
    async submitRating() {
      if (this.busy || !this.rate.rating || !CFG.urls?.rate) return;
      this.busy = true;
      // Tanlangan teglardan faqat ko'rinib turganlari (baho o'zgargan bo'lsa — eski teglar tashlanadi)
      const visible = this.rateTags.filter((x) => x.good === this.rate.rating >= 4).map((x) => x.key);
      const res = await postJSON(CFG.urls.rate.replace("{id}", this.o.publicId), {
        rating: this.rate.rating,
        courierRating: this.rate.courier || null,
        tags: this.rate.tags.filter((k) => visible.includes(k)),
        comment: this.rate.comment,
      });
      this.busy = false;
      if (!res.ok) return Alpine.store("toast").show(res.data?.errors?.form || res.data?.errors?.rating || t("Something went wrong. Please try again."));
      this.o = { ...this.o, canRate: false, rated: res.data.rated };
      Alpine.store("toast").show(res.data.message);
    },
    init() {
      if (!this.o.active || !CFG.urls?.status) return;
      this._timer = setInterval(() => this.poll(), 5000);
      this._onVisible = () => !document.hidden && this.poll();
      document.addEventListener("visibilitychange", this._onVisible);
    },
    destroy() {
      clearInterval(this._timer);
      document.removeEventListener("visibilitychange", this._onVisible);
    },
    async poll() {
      if (document.hidden) return;
      try {
        const res = await fetch(CFG.urls.status.replace("{id}", this.o.publicId), { headers: { Accept: "application/json" } });
        if (!res.ok) return;
        const data = await res.json();
        const changed = data.order.status !== this.o.status;
        this.o = data.order;
        if (changed) {
          Alpine.store("toast").show(tf("Order #%s: %s", this.o.id, this.o.statusLabel));
          if (navigator.vibrate) navigator.vibrate(80);
        }
        if (!this.o.active) clearInterval(this._timer);
      } catch {
        /* tarmoq uzildi — keyingi safar */
      }
    },
    /** Chiziq: 1-qadam — 0%, 4-qadam — 100% */
    get percent() {
      return this.o.step ? ((this.o.step - 1) / (this.o.steps.length - 1)) * 100 : 0;
    },
  }));

  /* ---------------- PWA push-bildirishnomalar (templates/pwa/sw.js, apps/notifications/push.py) ----------------
   * VAPID kaliti bo'lsa va brauzer qo'llasa (Telegram ichida — yo'q) "🔔 Xabar berish" tugmasi ko'rinadi.
   * Mehmon — aniq buyurtmaga, kirgan mijoz — barcha buyurtmalariga obuna bo'ladi.
   */
  const PUSH_KEY = "pizzashop_push_v1";
  Alpine.store("push", {
    key: document.querySelector('meta[name="vapid-key"]')?.content || "",
    busy: false,
    done: (() => {
      try {
        return JSON.parse(localStorage.getItem(PUSH_KEY)) || [];
      } catch {
        return [];
      }
    })(),
    get supported() {
      return !!(this.key && CFG.urls?.pushSubscribe && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window)
        && Notification.permission !== "denied";
    },
    /** scope: buyurtma public_id yoki "me" (kirgan mijoz) */
    isOn(scope) {
      return Notification?.permission === "granted" && (this.done.includes(scope) || this.done.includes("me"));
    },
    async enable(scope) {
      if (this.busy || !this.supported) return;
      this.busy = true;
      try {
        if ((await Notification.requestPermission()) !== "granted") {
          this.busy = false;
          return Alpine.store("toast").show(t("Notifications are blocked in the browser settings"));
        }
        const reg = await navigator.serviceWorker.ready;
        const raw = atob(this.key.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (this.key.length % 4)) % 4));
        const appKey = Uint8Array.from(raw, (c) => c.charCodeAt(0));
        const sub = (await reg.pushManager.getSubscription()) || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: appKey }));
        const res = await postJSON(CFG.urls.pushSubscribe, { subscription: sub.toJSON(), order: scope === "me" ? null : scope });
        if (!res.ok) throw new Error(res.data?.errors?.form);
        this.done = [...new Set([...this.done, scope])];
        localStorage.setItem(PUSH_KEY, JSON.stringify(this.done));
        Alpine.store("toast").show(res.data.message);
      } catch (e) {
        Alpine.store("toast").show(e?.message || t("Something went wrong. Please try again."));
      }
      this.busy = false;
    },
  });

  /* ---------------- "O'tgan safargidek" — oldingi buyurtmani savatchaga qayta yuklash ---------------- */
  Alpine.store("reorder", {
    busy: null,
    async run(publicId) {
      if (this.busy || !CFG.urls?.reorder) return;
      this.busy = publicId;
      const res = await postJSON(CFG.urls.reorder.replace("{id}", publicId), {});
      this.busy = null;
      if (!res.ok) return Alpine.store("toast").show(res.data?.errors?.form || t("Something went wrong. Please try again."));
      Alpine.store("cart").addMany(res.data.items);
      if (res.data.skipped) Alpine.store("toast").show(tf("%s dishes are no longer available and were skipped", res.data.skipped));
    },
  });

  /* ---------------- Rasmli sharh: 1–5 yulduz, izoh, rasm ---------------- */
  Alpine.data("reviewForm", () => ({
    open: false,
    orderId: null,
    productId: null,
    productName: "",
    rating: 0,
    hover: 0,
    text: "",
    file: null,
    preview: "",
    errors: {},
    loading: false,
    done: {}, // "orderId:productId" → true (shu sahifada qayta ko'rsatmaslik uchun)
    show(orderId, productId, name) {
      Object.assign(this, { open: true, orderId, productId, productName: name, rating: 0, hover: 0, text: "", file: null, preview: "", errors: {} });
    },
    pick(e) {
      const f = e.target.files[0];
      this.errors.photo = "";
      if (!f) return;
      if (f.size > 8 * 1024 * 1024) {
        this.errors.photo = t("The photo is too large (max 8 MB).");
        e.target.value = "";
        return;
      }
      this.file = f;
      this.preview = URL.createObjectURL(f);
    },
    async submit() {
      this.errors = {};
      if (!this.rating) return (this.errors.rating = t("Choose from 1 to 5 stars."));
      const fd = new FormData();
      fd.append("order", this.orderId);
      fd.append("product", this.productId);
      fd.append("rating", this.rating);
      fd.append("text", this.text);
      if (this.file) fd.append("photo", this.file);
      this.loading = true;
      try {
        const res = await fetch(CFG.urls.review, {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRFToken": csrfToken(), Accept: "application/json" },
          body: fd,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          this.errors = data.errors || { form: t("Something went wrong. Please try again.") };
          return;
        }
        this.done[`${this.orderId}:${this.productId}`] = true;
        this.open = false;
        Alpine.store("toast").show(data.message);
      } catch {
        this.errors = { form: t("No connection. Check your internet and try again.") };
      } finally {
        this.loading = false;
      }
    },
  }));

  /* ---------------- Xarita: Leaflet + OpenStreetMap (kalitsiz), manzil — Nominatim ----------------
   * Markazdagi pin qimirlamaydi, xarita suriladi: to'xtaganda koordinata va manzil matni yangilanadi.
   */
  const LEAFLET = {
    css: ["https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="],
    js: ["https://unpkg.com/leaflet@1.9.4/dist/leaflet.js", "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="],
  };
  let leafletPromise = null;
  function loadLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    leafletPromise ||= new Promise((resolve, reject) => {
      const css = Object.assign(document.createElement("link"), { rel: "stylesheet", href: LEAFLET.css[0], integrity: LEAFLET.css[1], crossOrigin: "" });
      const js = Object.assign(document.createElement("script"), { src: LEAFLET.js[0], integrity: LEAFLET.js[1], crossOrigin: "" });
      js.onload = () => resolve(window.L);
      js.onerror = () => {
        leafletPromise = null;
        reject(new Error("leaflet"));
      };
      document.head.append(css, js);
    });
    return leafletPromise;
  }
  window.loadLeaflet = loadLeaflet; // Super Admin: zonalar xaritasi

  const NOMINATIM = "https://nominatim.openstreetmap.org";
  // OSM da o'zbekcha nom bo'lmasa — lotin (inglizcha) nom, kirillcha mahalliy nom emas ("улица К.Ниезий" o'rniga)
  const langParam = () => { const l = document.documentElement.lang || "uz"; return l === "uz" ? "uz,en" : l; };

  Alpine.data("mapPicker", () => ({
    map: null,
    point: null, // { lat, lng }
    address: "",
    resolving: false,
    failed: false,
    query: "",
    results: [],
    locating: false,
    _geoTimer: null,

    init() {
      this.$watch("$store.checkout.mapOpen", (open) => {
        document.body.style.overflow = open ? "hidden" : "";
        if (open) this.open();
      });
    },
    async open() {
      const co = this.$store.checkout;
      const start = co.location || CFG.restaurant || { lat: 41.311081, lng: 69.240562 };
      this.point = { lat: start.lat, lng: start.lng };
      this.address = co.location?.address || "";
      this.failed = false;
      let L;
      try {
        L = await loadLeaflet();
      } catch {
        this.failed = true;
        return;
      }
      await this.$nextTick();
      if (!this.map) {
        this.map = L.map(this.$refs.map, { zoomControl: false, attributionControl: true }).setView([start.lat, start.lng], 16);
        L.control.zoom({ position: "bottomright" }).addTo(this.map);
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
          referrerPolicy: "strict-origin-when-cross-origin", // OSM Referer'siz plitkani 403 bilan bloklaydi
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        }).addTo(this.map);
        if (CFG.restaurant) {
          L.circleMarker([CFG.restaurant.lat, CFG.restaurant.lng], { radius: 9, color: "#FE9C1C", fillColor: "#FF5D29", fillOpacity: 1, weight: 3 })
            .addTo(this.map)
            .bindTooltip(t("PizzaShop kitchen"));
        }
        this.map.on("moveend", () => {
          const c = this.map.getCenter();
          this.point = { lat: +c.lat.toFixed(6), lng: +c.lng.toFixed(6) };
          this.reverse();
        });
      } else {
        this.map.setView([start.lat, start.lng], 16);
      }
      setTimeout(() => this.map.invalidateSize(), 60);
      if (!this.address) this.reverse();
    },
    close() {
      this.$store.checkout.mapOpen = false;
      this.results = [];
    },
    get km() {
      const origin = nearestBranch(this.point);
      return this.point && origin ? roadKm(origin, this.point) : null;
    },
    get tariff() {
      return deliveryRule(this.point, this.km);
    },
    reverse() {
      clearTimeout(this._geoTimer);
      this.resolving = true;
      // Nominatim: sekundiga 1 tadan ko'p so'rov yubormaslik
      this._geoTimer = setTimeout(async () => {
        const { lat, lng } = this.point;
        try {
          const res = await fetch(`${NOMINATIM}/reverse?format=jsonv2&zoom=18&addressdetails=1&lat=${lat}&lon=${lng}&accept-language=${langParam()}`);
          const data = await res.json();
          const a = data.address || {};
          const short = [a.road || a.pedestrian || a.neighbourhood || a.suburb, a.house_number].filter(Boolean).join(", ");
          const area = a.city_district || a.suburb || a.city || a.town || "";
          this.address = [short, area].filter(Boolean).join(", ") || data.display_name || `${lat}, ${lng}`;
        } catch {
          this.address = `${lat}, ${lng}`;
        }
        this.resolving = false;
      }, 700);
    },
    async search() {
      const q = this.query.trim();
      if (q.length < 3) return;
      try {
        const res = await fetch(`${NOMINATIM}/search?format=jsonv2&limit=5&countrycodes=uz&accept-language=${langParam()}&q=${encodeURIComponent(q)}`);
        this.results = (await res.json()).map((r) => ({ label: r.display_name, lat: +r.lat, lng: +r.lon }));
        if (!this.results.length) Alpine.store("toast").show(t("Nothing found. Move the map to your building instead."));
      } catch {
        this.results = [];
      }
    },
    pick(r) {
      this.results = [];
      this.query = "";
      this.map.setView([r.lat, r.lng], 17);
    },
    locate() {
      if (!navigator.geolocation) return Alpine.store("toast").show(t("Your browser cannot detect location"));
      this.locating = true;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          this.locating = false;
          this.map.setView([pos.coords.latitude, pos.coords.longitude], 17);
        },
        () => {
          this.locating = false;
          Alpine.store("toast").show(t("Location access denied. Move the map to your building."));
        },
        { enableHighAccuracy: true, timeout: 10000 }
      );
    },
    confirm() {
      if (!this.point || this.resolving) return;
      this.$store.checkout.setLocation({ ...this.point, address: this.address });
      this.close();
    },
  }));
});
