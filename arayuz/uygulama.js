import { DILLER } from "./diller.js";

const $ = (secici) => document.querySelector(secici);
const EN_BUYUK_PDF = 50 * 1024 * 1024;

let dil = baslangicDili();
let belgeler = []; // sunucudaki notlar
let yuklenenler = []; // yüklemesi süren dosyalar
const haric = new Set(); // işareti kaldırılmış notlar
const turlar = eskiSohbet(); // sorular ve cevapları
let acik = null; // sağda görünen sayfa: { belge, sayfa, kutular }
let istek = null; // süren cevap, "Durdur" bunu keser
let yoklama; // işlenen not varken durumunu soran zamanlayıcı

// ---------------------------------------------------------------- Sohbeti saklama

/** Sayfa yenilenince sohbet kaybolmasın diye biten sorular bu tarayıcıda tutulur. */
function eskiSohbet() {
  try {
    return JSON.parse(localStorage.getItem("sohbet") ?? "[]").map((t) => ({ ...t, kutu: turKutusu() }));
  } catch {
    return [];
  }
}

function sohbetiSakla() {
  try {
    const bitenler = turlar.filter((t) => t.durum === "bitti").slice(-30);
    localStorage.setItem("sohbet", JSON.stringify(bitenler.map(({ kutu, ...t }) => t)));
  } catch {
    // Tarayıcı saklamaya izin vermiyor: sohbet yalnızca sayfa açıkken durur.
  }
}

function turKutusu() {
  const kutu = document.createElement("article");
  kutu.className = "tur";
  return kutu;
}

// ---------------------------------------------------------------- Dil

function baslangicDili() {
  const secilen = localStorage.getItem("dil");
  if (secilen in DILLER) return secilen;
  const tarayici = navigator.languages.map((l) => l.slice(0, 2)).find((l) => l in DILLER);
  return tarayici ?? "en";
}

function metin(anahtar, ...degerler) {
  const deger = DILLER[dil][anahtar];
  return typeof deger === "function" ? deger(...degerler) : deger;
}

const hataMetni = (kod) => DILLER[dil].hata[kod] ?? DILLER[dil].hata.bilinmeyen;

function diliUygula() {
  document.documentElement.lang = dil;
  document.title = metin("uygulama");
  for (const o of document.querySelectorAll("[data-metin]")) o.textContent = metin(o.dataset.metin);
  for (const o of document.querySelectorAll("[data-ipucu]")) o.placeholder = metin(o.dataset.ipucu);
  for (const o of document.querySelectorAll("[data-etiket]")) o.ariaLabel = o.title = metin(o.dataset.etiket);
  for (const o of document.querySelectorAll("[data-dil]")) o.ariaPressed = String(o.dataset.dil === dil);
  $("#sor").textContent = metin(istek ? "durdur" : "sor");
  belgeleriCiz();
  turlar.forEach(turuCiz);
  sayfayiCiz();
  onerileriCiz();
}

// ---------------------------------------------------------------- Yardımcılar

/** HTML ögesi kurar. Metinler hep textContent olarak girer, dosya adı veya cevap HTML çalıştıramaz. */
function oge(ad, ozellikler = {}, ...cocuklar) {
  const o = document.createElement(ad);
  for (const [anahtar, deger] of Object.entries(ozellikler)) {
    if (typeof deger === "function") o.addEventListener(anahtar, deger);
    else if (anahtar in o) o[anahtar] = deger;
    else o.setAttribute(anahtar, deger);
  }
  o.append(...cocuklar);
  return o;
}

class Hata extends Error {}

async function api(yol, secenekler) {
  let yanit;
  try {
    yanit = await fetch("/api" + yol, secenekler);
  } catch (hata) {
    throw hata.name === "AbortError" ? hata : new Hata("baglanti");
  }
  if (!yanit.ok) throw new Hata((await yanit.json().catch(() => ({}))).detail);
  return yanit;
}

/** Sunucunun satır satır gönderdiği JSON'ları geldikçe verir. */
async function* satirlar(yanit) {
  const okuyucu = yanit.body.pipeThrough(new TextDecoderStream()).getReader();
  let artan = "";
  while (true) {
    const { value, done } = await okuyucu.read();
    if (done) return;
    const parcalar = (artan + value).split("\n");
    artan = parcalar.pop();
    for (const parca of parcalar) if (parca) yield JSON.parse(parca);
  }
}

// ---------------------------------------------------------------- Notlar

async function belgeleriYenile() {
  clearTimeout(yoklama);
  const oncekiDurum = new Map(belgeler.map((b) => [b.id, b.durum]));
  try {
    belgeler = await (await api("/belgeler")).json();
  } catch (hata) {
    yuklemeHatasi(hataMetni(hata.message));
    yoklama = setTimeout(belgeleriYenile, 3000);
    return;
  }
  belgeleriCiz();
  // Silinen bir nota dayanan sayfa numaralarına artık basılamaz.
  if (belgeler.length !== oncekiDurum.size) turlar.filter((t) => t.durum === "bitti").forEach(turuCiz);
  const yeniHazir = belgeler.findLast((b) => b.durum === "hazir" && oncekiDurum.get(b.id) !== "hazir");
  if (yeniHazir && !istek) sayfayiAc(yeniHazir.id, 1);
  if (yeniHazir) konulariAl(yeniHazir.id);
  if (belgeler.some((b) => b.durum === "isleniyor")) yoklama = setTimeout(belgeleriYenile, 800);
}

function belgeleriCiz() {
  const odak = document.activeElement?.dataset.odak;
  $("#belgeler").replaceChildren(...belgeler.map(belgeSatiri), ...yuklenenler.map(yuklenenSatiri));
  if (odak) document.querySelector(`[data-odak="${odak}"]`)?.focus();

  const hazirSayisi = belgeler.filter((b) => b.durum === "hazir").length;
  $("#secim-aciklama").hidden = hazirSayisi < 2;
  $("#ilk").hidden = belgeler.length + yuklenenler.length > 0 || turlar.length > 0;
  $("#hazir").hidden = !hazirSayisi || turlar.length > 0;
  $("#form").hidden = !hazirSayisi && !turlar.length;
  $("#temizle").hidden = !turlar.length;
  kapsamiCiz();
}

function kapsamiCiz() {
  const hazirlar = belgeler.filter((b) => b.durum === "hazir");
  $("#kapsam").textContent = metin("kapsam", hazirlar.filter((b) => !haric.has(b.id)).length, hazirlar.length);
}

function sayfaResmi(belge, sayfa, kucuk = true) {
  return oge("img", { alt: "", decoding: "sync", loading: "lazy", src: `/api/belgeler/${belge}/sayfa/${sayfa}${kucuk ? "?kucuk=1" : ""}` });
}

let konular = []; // son eklenen notun başlıkları, örnek soru olarak önerilir: { belge, baslik, sayfa }

async function konulariAl(id) {
  try {
    konular = (await (await api(`/belgeler/${id}/basliklar`)).json()).map((k) => ({ ...k, belge: id }));
  } catch {
    konular = []; // öneriler olmadan da soru sorulabilir
  }
  onerileriCiz();
}

/** Dikey sayfanın kenar boşluğu kırpılır, yatay slayt tam genişlikte görünür. */
function oneriResmi(k) {
  const resim = sayfaResmi(k.belge, k.sayfa);
  resim.addEventListener("load", () => resim.classList.toggle("yatay", resim.naturalWidth > resim.naturalHeight));
  return resim;
}

function onerileriCiz() {
  const oneri = (soru, ...icerik) => oge("li", {}, oge("button", { className: "oneri", click: () => !istek && sor(soru) }, ...icerik));
  $("#oneriler").replaceChildren(
    oneri(metin("genel_soru"), oge("span", { className: "oneri-ad" }, metin("genel_soru"))),
    ...konular.map((k) =>
      oneri(
        metin("konu_sorusu", k.baslik),
        oge("div", { className: "oneri-resim" }, oneriResmi(k)),
        oge("span", { className: "oneri-ad" }, metin("konu_sorusu", k.baslik)),
        oge("span", { className: "bilgi" }, metin("sayfa_kisa", k.sayfa)),
      ),
    ),
  );
}

function belgeSatiri(b) {
  const hazir = b.durum === "hazir";
  const bilgi = { hazir: metin("sayfa_adet", b.sayfa), isleniyor: metin("isleniyor", b.islenen, b.sayfa) };
  const ac = oge(
    "button",
    { className: "ac", disabled: !hazir, "aria-label": metin("ac", b.ad), "data-odak": "ac" + b.id, click: () => sayfayiAc(b.id, 1, [], true) },
    oge("span", { className: "ad", title: b.ad }, b.ad),
    oge("span", { className: b.durum === "hata" ? "bilgi hata" : "bilgi" }, bilgi[b.durum] ?? hataMetni(b.hata)),
  );
  if (hazir && b.metinsiz) ac.append(oge("span", { className: "bilgi" }, metin("metinsiz", b.metinsiz)));
  if (b.durum === "isleniyor") ac.append(oge("progress", { max: b.sayfa, value: b.islenen }));

  const kucuk = oge("div", { className: "kucuk-sayfa" });
  if (hazir) kucuk.append(sayfaResmi(b.id, 1));
  const secim = oge("input", { type: "checkbox", checked: hazir && !haric.has(b.id), disabled: !hazir, "aria-label": metin("ara", b.ad), "data-odak": "sec" + b.id });
  secim.addEventListener("change", () => {
    secim.checked ? haric.delete(b.id) : haric.add(b.id);
    kapsamiCiz();
  });
  const sil = oge("button", { className: "sil", "aria-label": metin("sil", b.ad), title: metin("sil", b.ad), "data-odak": "sil" + b.id, click: () => belgeyiSil(b) });
  return oge("li", { className: acik?.belge === b.id ? "belge acik" : "belge" }, secim, kucuk, ac, sil);
}

function yuklenenSatiri(ad) {
  const yazi = oge("div", { className: "ac" }, oge("span", { className: "ad" }, ad), oge("span", { className: "bilgi" }, metin("yukleniyor")));
  return oge("li", { className: "belge" }, oge("span"), oge("div", { className: "kucuk-sayfa" }), yazi);
}

function yuklemeHatasi(yazi) {
  // İlk ekranda (telefonda sol sütun kapalıyken de) görünsün diye hata iki yerden birine yazılır.
  $("#yukleme-hatasi").textContent = yazi;
  $("#yukleme-hatasi").hidden = !yazi;
  $("#ilk").querySelector(".hata")?.remove();
  if (yazi && !$("#ilk").hidden) $("#ilk .birak").after(oge("p", { className: "hata", role: "alert" }, yazi));
}

async function yukle(dosyalar) {
  const hatalar = [];
  yuklenenler = dosyalar.map((d) => d.name);
  yuklemeHatasi("");
  belgeleriCiz();
  for (const dosya of dosyalar) {
    try {
      if (dosya.size > EN_BUYUK_PDF) throw new Hata("buyuk");
      const basliklar = { "Content-Type": "application/pdf", "X-Dosya-Adi": encodeURIComponent(dosya.name) };
      belgeler.push(await (await api("/belgeler", { method: "POST", headers: basliklar, body: dosya })).json());
    } catch (hata) {
      hatalar.push(`${dosya.name}: ${hataMetni(hata.message)}`);
    }
    yuklenenler.shift();
    belgeleriCiz();
  }
  yuklemeHatasi(hatalar.join("\n"));
  belgeleriYenile();
}

async function belgeyiSil(b) {
  if (!confirm(metin("sil_onay", b.ad))) return;
  try {
    await api(`/belgeler/${b.id}`, { method: "DELETE" });
  } catch (hata) {
    return yuklemeHatasi(hataMetni(hata.message));
  }
  haric.delete(b.id);
  if (acik?.belge === b.id) acik = null;
  await belgeleriYenile();
  sayfayiCiz();
}

// ---------------------------------------------------------------- Soru ve cevap

async function sor(soru) {
  const tur = { soru, cevap: "", kaynaklar: [], durum: "araniyor", kutu: turKutusu() };
  const gecmis = turlar.filter((t) => t.durum === "bitti" && t.bulundu).slice(-2);
  turlar.push(tur);
  $("#konusma").append(tur.kutu);
  belgeleriCiz();
  turuCiz(tur);
  $("#akis").scrollTop = $("#akis").scrollHeight;

  istek = new AbortController();
  $("#sor").textContent = metin("durdur");
  try {
    const yanit = await api("/sor", {
      method: "POST",
      signal: istek.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        soru,
        dil,
        belgeler: belgeler.filter((b) => b.durum === "hazir" && !haric.has(b.id)).map((b) => b.id),
        gecmis: gecmis.map((t) => ({ soru: t.soru, cevap: t.cevap })),
      }),
    });
    for await (const olay of satirlar(yanit)) olayiIsle(tur, olay);
  } catch (hata) {
    tur.durum = hata.name === "AbortError" ? "durduruldu" : "hata";
    tur.hata = hata instanceof Hata ? hata.message : "baglanti";
  }
  istek = null;
  $("#sor").textContent = metin("sor");
  turuCiz(tur);
  sohbetiSakla();
}

function tekrarSor(tur) {
  if (istek) return;
  turlar.splice(turlar.indexOf(tur), 1);
  tur.kutu.remove();
  sor(tur.soru);
}

function sohbetiTemizle() {
  if (!confirm(metin("temizle_onay"))) return;
  istek?.abort();
  turlar.splice(0).forEach((t) => t.kutu.remove());
  sohbetiSakla();
  belgeleriCiz();
  sayfayiCiz();
}

/** Cevabı sayfa numaralarıyla birlikte panoya alır. */
async function kopyala(tur, dugme) {
  const sayfa = (no) => tur.kaynaklar.find((k) => k.no === no);
  const cevap = tur.satirlar
    .map((satir) => satir.map((c, i) => c.metin + (c.kaynak && c.kaynak !== satir[i + 1]?.kaynak ? ` (${metin("sayfa_kisa", sayfa(c.kaynak).sayfa)})` : "")).join(" "))
    .join("\n")
    .replaceAll("**", "");
  if (!(await panoyaYaz(`${tur.soru}\n${cevap}`))) return;
  dugme.textContent = metin("kopyalandi");
  setTimeout(() => (dugme.textContent = metin("kopyala")), 1500);
}

/** Wi-Fi adresi http olduğu için orada navigator.clipboard yoktur, eski yöntem kullanılır. */
async function panoyaYaz(yazi) {
  if (navigator.clipboard) return navigator.clipboard.writeText(yazi).then(() => true, () => false);
  const alan = oge("textarea", { value: yazi, className: "gizli" });
  document.body.append(alan);
  alan.select();
  const oldu = document.execCommand("copy");
  alan.remove();
  return oldu;
}

function olayiIsle(tur, olay) {
  if (olay.tip === "metin") {
    tur.durum = "yaziyor";
    tur.cevap += olay.metin;
  } else if (olay.tip === "kaynaklar") {
    tur.durum = "okuyor";
    tur.kaynaklar = olay.kaynaklar;
  } else if (olay.tip === "bitti") {
    Object.assign(tur, { durum: "bitti", bulundu: olay.bulundu, satirlar: olay.cevap, kaynaklar: olay.kaynaklar });
    tur.cevap = olay.cevap.map((satir) => satir.map((c) => c.metin).join(" ")).join("\n");
    const ilk = olay.kaynaklar[0];
    if (ilk) sayfayiAc(ilk.belge, ilk.sayfa, ilk.kutular);
  } else {
    throw new Hata(olay.kod);
  }
  turuCiz(tur);
}

function turuCiz(tur) {
  const akis = $("#akis");
  const altta = akis.scrollHeight - akis.scrollTop - akis.clientHeight < 80;
  const icerik = [oge("h2", {}, tur.soru)];

  if (tur.durum === "araniyor") icerik.push(oge("p", { className: "calisiyor" }, metin("araniyor")));
  if (tur.durum === "okuyor") {
    const sayfalar = [...new Set(tur.kaynaklar.map((k) => metin("sayfa_kisa", k.sayfa)))];
    const liste = sayfalar.slice(0, 4).join(", ") + (sayfalar.length > 4 ? "…" : "");
    icerik.push(oge("p", { className: "calisiyor" }, metin("okunuyor", liste)));
  }
  if (tur.durum === "bitti" && !tur.bulundu) icerik.push(oge("p", {}, metin("yok")));
  else if (tur.cevap) icerik.push(cevapKutusu(tur));
  if (tur.satirlar?.flat().some((c) => c.supheli)) icerik.push(oge("p", { className: "aciklama" }, metin("supheli")));
  if (tur.durum === "durduruldu") icerik.push(oge("p", { className: "aciklama" }, metin("durduruldu")));
  if (tur.durum === "hata") icerik.push(oge("p", { className: "hata", role: "alert" }, hataMetni(tur.hata)));
  if (tur.durum === "bitti" && tur.kaynaklar.length) icerik.push(kaynakListesi(tur));
  if (tur.durum === "bitti" && tur.bulundu) {
    icerik.push(oge("button", { className: "yazi-dugme", click: (olay) => kopyala(tur, olay.currentTarget) }, metin("kopyala")));
  } else if (tur.durum === "durduruldu" || tur.durum === "hata") {
    icerik.push(oge("button", { className: "yazi-dugme", click: () => tekrarSor(tur) }, metin("tekrar")));
  }

  tur.kutu.replaceChildren(...icerik);
  if (altta) akis.scrollTop = akis.scrollHeight;
}

/** Cevabı çizer: basit Markdown (liste, kalın, kod) ve cümle sonlarında dayandığı sayfa. */
function cevapKutusu(tur) {
  const kutu = oge("div", { className: "cevap" });
  // Cevap yazılırken düz metindir, bitince cümle cümle ve kaynaklarıyla gelir.
  const satirlar = tur.satirlar ?? tur.cevap.split("\n").flatMap((s) => (s.trim() ? [[{ metin: s }]] : []));
  const cumleler = satirlar.flat();
  let liste = null;
  for (const satir of satirlar) {
    const madde = satir[0].metin.match(/^\s*(?:[-*•]|(\d+)[.)])\s+/);
    const icerik = satir.flatMap((cumle, sira) => {
      const yazi = satirIci(sira || !madde ? cumle.metin : cumle.metin.slice(madde[0].length));
      const parcalar = cumle.supheli ? [oge("span", { className: "supheli" }, ...yazi)] : yazi;
      // Aynı sayfaya dayanan ardışık cümlelerin yalnızca sonuncusunda sayfa numarası olur.
      const sonraki = cumleler[cumleler.indexOf(cumle) + 1];
      const kaynak = cumle.kaynak !== sonraki?.kaynak && tur.kaynaklar.find((k) => k.no === cumle.kaynak);
      return kaynak ? [...parcalar, " ", atif(kaynak), " "] : [...parcalar, " "];
    });
    const etiket = !madde ? "p" : madde[1] ? "ol" : "ul";
    if (!madde) kutu.append(oge("p", {}, ...icerik));
    else if (liste?.localName === etiket) liste.append(oge("li", {}, ...icerik));
    else kutu.append(oge(etiket, madde[1] ? { start: Number(madde[1]) } : {}, oge("li", {}, ...icerik)));
    liste = madde ? kutu.lastElementChild : null;
  }
  return kutu;
}

function satirIci(yazi) {
  return yazi
    .replace(/^#+\s*/, "")
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/)
    .map((parca) => {
      if (/^\*\*.+\*\*$/.test(parca)) return oge("strong", {}, parca.slice(2, -2));
      if (/^`.+`$/.test(parca)) return oge("code", {}, parca.slice(1, -1));
      return parca;
    });
}

const silinmis = (k) => !belgeler.some((b) => b.id === k.belge);
const goruluyor = (k) => acik?.belge === k.belge && acik.sayfa === k.sayfa;

function atif(kaynak) {
  return oge(
    "button",
    { className: goruluyor(kaynak) ? "atif acik" : "atif", "data-yer": `${kaynak.belge}/${kaynak.sayfa}`, title: kaynak.ad, disabled: silinmis(kaynak), click: () => sayfayiAc(kaynak.belge, kaynak.sayfa, kaynak.kutular, true) },
    metin("sayfa_kisa", kaynak.sayfa),
  );
}

/** Her kaynak, sayfanın kendisinden kesilmiş bir parçadır. Çok kaynak varsa kalanı yalnızca numara olur. */
function kaynakListesi(tur) {
  const kartlar = tur.kaynaklar.slice(0, 4).map((k) => {
    // Cümle satır ortasında başlayabilir: en soldaki satırdan, en üstteki kutudan itibaren göster.
    const sol = Math.min(0.6, ...k.kutular.map((kutu) => kutu[0]));
    const ust = k.kutular[0]?.[1] ?? 0;
    const kesit = oge("div", { className: "kesit-sayfa" }, silinmis(k) ? "" : sayfaResmi(k.belge, k.sayfa, false), ...vurgular(k.kutular));
    kesit.style.transform = `translate(calc(${-sol * 100}% + 16px), calc(${-ust * 100}% + 16px))`;
    return oge(
      "button",
      {
        className: goruluyor(k) ? "kaynak acik" : "kaynak",
        disabled: silinmis(k),
        "data-yer": `${k.belge}/${k.sayfa}`,
        "aria-label": `${metin("sayfa_kisa", k.sayfa)}, ${k.ad}: ${k.alinti}`,
        click: () => sayfayiAc(k.belge, k.sayfa, k.kutular, true),
      },
      oge("div", { className: "kesit" }, kesit),
      oge("span", { className: "atif" }, metin("sayfa_kisa", k.sayfa)),
      oge("span", { className: "dosya" }, k.ad),
    );
  });
  const kalan = tur.kaynaklar.slice(4).map(atif);
  return oge(
    "div",
    { className: "kaynaklar" },
    oge("h3", {}, metin(tur.bulundu ? "kaynaklar" : "yakin")),
    oge("div", { className: "kartlar" }, ...kartlar),
    ...(kalan.length ? [oge("div", { className: "kalan" }, ...kalan)] : []),
  );
}

/** Sayfa resminin üstüne konan fosforlu kalem çizgileri. */
function vurgular(kutular) {
  return kutular.map(([sol, ust, sag, alt], sira) => {
    const vurgu = oge("div", { className: "vurgu" });
    vurgu.style.cssText = `left:${sol * 100 - 0.4}%;top:${ust * 100}%;width:${(sag - sol) * 100 + 0.8}%;height:${(alt - ust) * 100}%;--sira:${sira}`;
    return vurgu;
  });
}

// ---------------------------------------------------------------- Kaynak sayfa

/** katman: telefonda sayfayı tam ekran aç (yalnızca kullanıcı dokunduğunda). */
function sayfayiAc(belge, sayfa, kutular = [], katman = false) {
  acik = { belge, sayfa, kutular };
  sayfayiCiz();
  if (katman) {
    $("#sayfa").classList.add("gorunur");
    notlariGoster(false);
  }
  belgeleriCiz();
  for (const o of document.querySelectorAll("[data-yer]")) o.classList.toggle("acik", o.dataset.yer === `${belge}/${sayfa}`);
}

/** Notun tamamını gösteren şerit: tutamaç açık sayfada, sarı çizgiler cevapların geldiği sayfalarda. */
function seridiCiz(b) {
  $("#serit").hidden = !b || b.sayfa < 2;
  if (!b || b.sayfa < 2) return;
  Object.assign($("#serit-konum"), { max: b.sayfa, value: acik.sayfa });
  const sayfalar = new Set(turlar.filter((t) => t.bulundu).flatMap((t) => t.kaynaklar.filter((k) => k.belge === b.id).map((k) => k.sayfa)));
  $("#serit-izler").replaceChildren(
    ...[...sayfalar].map((n) => {
      const iz = oge("span");
      iz.style.left = `${((n - 1) / (b.sayfa - 1)) * 100}%`;
      return iz;
    }),
  );
}

function sayfayiCiz() {
  const b = acik && belgeler.find((x) => x.id === acik.belge);
  $("#sayfa-bas").hidden = $("#kagit").hidden = !b;
  $("#sayfa-bos").hidden = Boolean(b);
  seridiCiz(b);
  if (!b) return $("#sayfa").classList.remove("gorunur");

  $("#sayfa-ad").textContent = $("#sayfa-ad").title = b.ad;
  $("#sayfa-no").textContent = metin("sayfa_konum", acik.sayfa, b.sayfa);
  $("#onceki").disabled = acik.sayfa <= 1;
  $("#sonraki").disabled = acik.sayfa >= b.sayfa;
  $("#pdf-ac").href = `/api/belgeler/${b.id}/dosya#page=${acik.sayfa}`;

  const kagit = $("#kagit");
  const adres = `/api/belgeler/${b.id}/sayfa/${acik.sayfa}`;
  let resim = kagit.querySelector("img");
  if (resim?.getAttribute("src") !== adres) {
    kagit.style.aspectRatio = "210 / 297"; // resim gelene kadar A4 yer tutar
    resim = oge("img", { src: adres, alt: `${b.ad}, ${metin("sayfa_kisa", acik.sayfa)}` });
    resim.addEventListener("load", () => {
      kagit.style.aspectRatio = "";
      isaretle();
    });
    kagit.replaceChildren(resim);
    $("#masa").scrollTop = 0;
  } else if (resim.complete) {
    isaretle();
  }
}

/** Cevabın dayandığı satırların üstünü fosforlu kalemle çizer. */
function isaretle() {
  const kagit = $("#kagit");
  const anahtar = JSON.stringify(acik.kutular);
  if (kagit.dataset.kutular === anahtar && kagit.querySelector(".vurgu")) return;
  kagit.dataset.kutular = anahtar;
  kagit.querySelectorAll(".vurgu").forEach((v) => v.remove());
  kagit.append(...vurgular(acik.kutular));
  const ilk = kagit.querySelector(".vurgu");
  if (ilk) $("#masa").scrollTop = ilk.offsetTop - $("#masa").clientHeight / 3;
}

// ---------------------------------------------------------------- Olaylar

function notlariGoster(gorunur) {
  $("#notlar").classList.toggle("gorunur", gorunur);
  $("#notlar-ac").ariaExpanded = String(gorunur);
}

function soruyuGonder() {
  const soru = $("#soru").value.trim();
  if (!soru || istek) return;
  $("#soru").value = "";
  sor(soru);
}

$("#form").addEventListener("submit", (olay) => {
  olay.preventDefault();
  if (istek) istek.abort();
  else soruyuGonder();
});
$("#soru").addEventListener("keydown", (olay) => {
  if (olay.key !== "Enter" || olay.shiftKey || olay.isComposing) return;
  olay.preventDefault();
  soruyuGonder();
});

for (const dugme of document.querySelectorAll(".yukle")) dugme.addEventListener("click", () => $("#dosya").click());
$("#dosya").addEventListener("change", (olay) => {
  const dosyalar = [...olay.target.files];
  olay.target.value = ""; // aynı dosya silinip yeniden seçilebilsin
  yukle(dosyalar);
});

const dosyaMi = (olay) => olay.dataTransfer?.types.includes("Files");
document.addEventListener("dragover", (olay) => {
  if (!dosyaMi(olay)) return;
  olay.preventDefault();
  document.body.classList.add("surukleniyor");
});
document.addEventListener("dragleave", (olay) => {
  if (!olay.relatedTarget) document.body.classList.remove("surukleniyor");
});
document.addEventListener("drop", (olay) => {
  if (!dosyaMi(olay)) return;
  olay.preventDefault();
  document.body.classList.remove("surukleniyor");
  yukle([...olay.dataTransfer.files]);
});

for (const dugme of document.querySelectorAll("[data-dil]")) {
  dugme.addEventListener("click", () => {
    dil = dugme.dataset.dil;
    localStorage.setItem("dil", dil);
    diliUygula();
  });
}

$("#temizle").addEventListener("click", sohbetiTemizle);
$("#yakinlastir").addEventListener("click", (olay) => {
  const yakin = $("#kagit").classList.toggle("yakin");
  olay.currentTarget.ariaPressed = String(yakin);
  $("#masa").scrollLeft = 0;
});
$("#serit-konum").addEventListener("input", (olay) => {
  $("#sayfa-no").textContent = metin("sayfa_konum", olay.target.value, olay.target.max);
});
$("#serit-konum").addEventListener("change", (olay) => sayfayiAc(acik.belge, Number(olay.target.value)));
$("#onceki").addEventListener("click", () => sayfayiAc(acik.belge, acik.sayfa - 1));
$("#sonraki").addEventListener("click", () => sayfayiAc(acik.belge, acik.sayfa + 1));
$("#sayfa-kapat").addEventListener("click", () => $("#sayfa").classList.remove("gorunur"));
$("#notlar-ac").addEventListener("click", () => notlariGoster(true));
$("#notlar-kapat").addEventListener("click", () => notlariGoster(false));
document.addEventListener("keydown", (olay) => {
  if (olay.key !== "Escape") return;
  $("#sayfa").classList.remove("gorunur");
  notlariGoster(false);
});

$("#konusma").append(...turlar.map((t) => t.kutu));
diliUygula();
$("#akis").scrollTop = $("#akis").scrollHeight;
belgeleriYenile();
