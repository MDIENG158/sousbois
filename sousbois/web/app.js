'use strict';
const $ = (s, r = document) => r.querySelector(s);
const el = (nom, props = {}, ...enfants) => {
  const e = Object.assign(document.createElement(nom), props);
  e.append(...enfants);
  return e;
};
const nb = (v, d = 0) => v.toLocaleString('fr-FR', {minimumFractionDigits: d, maximumFractionDigits: d});
const calme = matchMedia('(prefers-reduced-motion: reduce)').matches;
const MAX_LISTE = 200;
const COULEURS = ['#e6c48a', '#79cf8c', '#f1efe9', '#8fa7b5'];

let R = null;            // dernier résultat
let choisi = null;       // identifiant de l'arbre affiché
let filtre = null;       // tranche de hauteur [bas, haut[
let couche = 'ensemble';
let silhouette = null;   // points de l'arbre affiché

// ---------- carte
const carte = L.map('carte', {crs: L.CRS.Simple, attributionControl: false, zoomSnap: 0.25, minZoom: -6,
  maxZoom: 6, zoomAnimation: !calme, fadeAnimation: !calme, renderer: L.canvas({padding: 0.5}), zoomControl: false, maxBoundsViscosity: 1});
L.control.zoom({zoomInTitle: 'Approcher', zoomOutTitle: 'Reculer'}).addTo(carte);
let fond = null;
const traces = new Map();
const pt = (x, y) => [y - R.emprise[1], x - R.emprise[0]];

function styler(a) {
  const t = traces.get(a.id);
  const visible = !filtre || (a.h >= filtre[0] && a.h < filtre[1]);
  if (a.id === choisi) {
    t.setStyle({color: '#ff8a4c', weight: 4, opacity: 1, fillColor: '#ff8a4c', fillOpacity: 0.4});
    t.bringToFront();
  } else {
    t.setStyle({color: '#f2f5ec', weight: 1.5, opacity: visible ? 0.95 : 0, fillColor: '#79cf8c', fillOpacity: visible ? 0.12 : 0});
  }
}

function afficherCouche(id) {
  couche = id;
  const c = R.couches.find(k => k.id === id);
  const cadre = [[0, 0], [R.emprise[3] - R.emprise[1], R.emprise[2] - R.emprise[0]]];
  const vieux = fond;
  fond = L.imageOverlay(`/api/couches/${id}.png?v=${R.version}`, cadre, {alt: c.titre}).addTo(carte);
  if (vieux) fond.once('load error', () => vieux.remove());
  document.querySelectorAll('#couches button').forEach(b => b.setAttribute('aria-pressed', b.dataset.id === id));
  const l = $('#legende'), g = c.legende;
  l.hidden = !g.couleurs;
  if (g.couleurs) {
    $('b', l).textContent = c.titre;
    $('p', l).textContent = c.aide;
    $('i', l).style.background = `linear-gradient(90deg,${g.couleurs.join()})`;
    const [bas, haut] = l.querySelectorAll('span');
    const d = g.haut - g.bas < 10 ? 1 : 0;
    bas.textContent = `${nb(g.bas, d)} ${g.unite}`;
    haut.textContent = `${nb(g.haut, d)} ${g.unite}`;
  }
}

function cadrer() {
  const [x0, y0, x1, y1] = R.emprise;
  carte.setMaxBounds(L.latLngBounds([0, 0], [y1 - y0, x1 - x0]).pad(0.03));
  carte.fitBounds([[0, 0], [y1 - y0, x1 - x0]], {animate: false});
  // l'image couvre la zone, comme sur la maquette
  const s = carte.getSize(), z = carte.getZoom(), k = Math.max(s.x / (x1 - x0), s.y / (y1 - y0));
  carte.setZoom(Math.max(z, Math.min(Math.log2(k), z + 1)), {animate: false});
}

// ---------- arbres
const trouver = id => R.arbres.find(a => a.id === id);

async function choisir(id, centrer = false) {
  const ancien = trouver(choisi), a = trouver(id);
  choisi = id;
  if (ancien) styler(ancien);
  if (!a) { $('#fiche').hidden = true; return; }
  styler(a);
  $('#fiche').hidden = false;
  $('#fiche h2').textContent = `Arbre de ${nb(a.h, 1)} m`;
  $('#detail').textContent = `${nb(a.s, 0)} m² de houppier. Lambert-93 : ${nb(a.x, 1)} ; ${nb(a.y, 1)}. Points du relevé, vus de côté.`;
  $('#fiche canvas').setAttribute('aria-label', `Silhouette d'un arbre de ${nb(a.h, 1)} mètres, dessinée avec les points du relevé`);
  document.querySelectorAll('#liste button').forEach(b => b.setAttribute('aria-current', +b.dataset.id === id));
  if (centrer) carte.panTo(pt(a.x, a.y), {animate: !calme});
  silhouette = null;
  dessiner('Lecture des points…');
  try {
    const r = await fetch(`/api/arbres/${id}/points?v=${R.version}`);
    if (!r.ok) throw new Error();
    const s = await r.json();
    if (choisi !== id) return;       // un autre arbre a été choisi entre-temps
    silhouette = s;
    dessiner();
  } catch {
    if (choisi === id) dessiner('Les points de cet arbre ne sont pas lisibles.');
  }
}

function dessiner(message) {
  const c = $('#fiche canvas'), r = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
  if (!w) return;
  c.width = w * r; c.height = h * r;
  const x = c.getContext('2d');
  x.scale(r, r);
  x.font = '13px Inter, sans-serif';
  if (!silhouette) {
    x.fillStyle = '#f2f5ec'; x.textAlign = 'center'; x.fillText(message || '', w / 2, h / 2);
    return;
  }
  const s = silhouette, k = Math.min((h - 44) / Math.max(s.h, 3), (w - 70) / (2 * s.demi)), bas = h - 20, mx = (w - 34) / 2;
  s.x.forEach((v, i) => {
    const px = mx + v * k, py = bas - s.z[i] * k;
    if (px < 2 || px > w - 48) return;
    x.fillStyle = COULEURS[s.g[i]];
    x.beginPath(); x.arc(px, py, 1.6, 0, 7); x.fill();
  });
  const cx = w - 22, haut = bas - s.h * k;
  x.strokeStyle = '#ff8a4c'; x.lineWidth = 1.5;
  x.beginPath(); x.moveTo(cx, haut); x.lineTo(cx, bas); x.moveTo(cx - 5, haut); x.lineTo(cx + 5, haut); x.moveTo(cx - 5, bas); x.lineTo(cx + 5, bas); x.stroke();
  x.fillStyle = '#f2f5ec'; x.textAlign = 'right';
  x.fillText(`${nb(s.h, 1)} m`, w - 8, haut - 8);
}

function histogramme() {
  const hmax = Math.max(...R.arbres.map(a => a.h), 0);
  const pas = hmax > 40 ? 5 : hmax > 24 ? 4 : 2;
  const debut = Math.floor(Math.min(...R.arbres.map(a => a.h)) / pas) * pas;
  const n = R.arbres.length ? Math.floor((hmax - debut) / pas) + 1 : 0;
  const tr = Array.from({length: n}, (_, i) => ({b: debut + i * pas, n: 0}));
  R.arbres.forEach(a => tr[Math.floor((a.h - debut) / pas)].n++);
  const m = Math.max(...tr.map(t => t.n), 1);
  $('#histo').replaceChildren(...tr.map(t => {
    const i = el('i');
    i.style.height = `${t.n ? Math.max(3, t.n / m * 70) : 0}px`;
    const b = el('button', {type: 'button', onclick: () => filtrer(filtre?.[0] === t.b ? null : [t.b, t.b + pas])},
      el('span', {textContent: nb(t.n)}), i, el('span', {textContent: t.b}));
    b.dataset.b = t.b;
    b.setAttribute('aria-pressed', 'false');
    b.setAttribute('aria-label', `De ${t.b} à ${t.b + pas} mètres : ${t.n} arbres`);
    return b;
  }));
}

function filtrer(f) {
  filtre = f;
  document.querySelectorAll('#histo button').forEach(b => b.setAttribute('aria-pressed', String(!!f && +b.dataset.b === f[0])));
  R.arbres.forEach(styler);
  lister();
}

function lister() {
  const cle = $('#tri').value;
  const v = R.arbres.filter(a => !filtre || (a.h >= filtre[0] && a.h < filtre[1])).sort((a, b) => b[cle] - a[cle]);
  const p = v.length > 1 ? 's' : '';
  $('#compte').textContent = !R.arbres.length ? 'Aucun arbre détecté'
    : filtre ? `${nb(v.length)} arbre${p} de ${filtre[0]} à ${filtre[1]} m` : `${nb(v.length)} arbre${p} et arbuste${p}`;
  $('#aide-histo').textContent = !R.arbres.length ? 'Essayez une hauteur minimale plus basse.'
    : filtre ? 'Cliquez de nouveau sur la barre pour tout revoir.' : 'Hauteur en mètres. Une barre filtre la carte et la liste.';
  $('.tri').hidden = !R.arbres.length;
  $('#liste').replaceChildren(...v.slice(0, MAX_LISTE).map(a => {
    const i = el('i');
    i.style.setProperty('--d', `${Math.min(30, Math.max(6, Math.sqrt(a.s) * 2.4))}px`);
    const b = el('button', {type: 'button', onclick: () => choisir(a.id, true)}, i,
      el('b', {textContent: `${nb(a.h, 1)} m`}), el('span', {textContent: `${nb(a.s)} m² de houppier`}));
    b.dataset.id = a.id;
    b.setAttribute('aria-current', String(a.id === choisi));
    return el('li', {}, b);
  }));
  $('#reste').textContent = v.length > MAX_LISTE ? `Et ${nb(v.length - MAX_LISTE)} autres, visibles sur la carte et dans l'export.` : '';
}

// ---------- fiabilité
function fiabilite() {
  const d = R.bilan.dalles, surf = d.reduce((s, t) => s + t.surface_m2, 0);
  const pct = d.reduce((s, t) => s + t.terrain_fiable_pct * t.surface_m2, 0) / surf;
  const rmse = cle => {
    const v = d.map(t => t.validation[cle]).filter(Boolean), n = v.reduce((s, e) => s + e.points, 0);
    return n ? Math.sqrt(v.reduce((s, e) => s + e.points * e.rmse_cm ** 2, 0) / n) : null;
  };
  const mes = [['points isolés', rmse('points_isoles')], ['blocs de 5 m', rmse('blocs_5m')]].filter(m => m[1] !== null);
  const m = Math.max(...mes.map(e => e[1]));
  const p = $('#p-fiab');
  const erreurs = Object.entries(R.bilan.erreurs).map(([n, e]) => el('p', {className: 'echec'}, el('b', {textContent: `${n} n'a pas été traité. `}), e));
  const seuil = nb(R.bilan.reglages.seuil_fiable);
  p.replaceChildren(...erreurs,
    el('section', {}, el('strong', {textContent: `${nb(pct)} %`}), el('h3', {textContent: `du terrain à moins de ${seuil} m d'une mesure`}),
      el('p', {className: 'doux', textContent: 'Le reste, surtout sous les bâtiments, est extrapolé. La couche Confiance montre où.'})),
    el('section', {}, el('h3', {textContent: 'Erreur du terrain calculé'}),
      el('p', {className: 'doux', textContent: mes.length ? 'On cache une partie du sol, on recalcule, on compare. Les blocs imitent un bâtiment.' : 'Pas assez de points au sol pour la mesurer.'}),
      ...mes.map(([n, v]) => { const i = el('i'); i.style.width = `${v / m * 100}%`; return el('div', {className: 'mesure'}, el('span', {textContent: n}), i, el('span', {textContent: `${nb(v, 1)} cm`})); })),
    el('section', {}, el('h3', {textContent: d.length > 1 ? `${nb(d.length)} dalles` : '1 dalle'}),
      el('p', {className: 'doux', textContent: `${nb(R.bilan.traitees)} calculées, ${nb(R.bilan.deja_a_jour)} déjà à jour, en ${nb(R.bilan.secondes, 1)} s.`}),
      el('div', {}, ...d.slice(0, MAX_LISTE).map(t => el('div', {className: 'dalle'}, el('b', {textContent: t.dalle}),
        el('span', {className: 'doux', textContent: `${nb(t.densite_pts_m2, 1)} points/m², ${nb(t.arbres)} arbres, ${nb(t.terrain_fiable_pct)} % proche d'une mesure`}))))));
}

// ---------- chargement
async function charger() {
  const r = await fetch('/api/resultat');
  if (!r.ok) throw new Error('Le résultat n\'a pas pu être lu.');
  R = await r.json();
  filtre = null; choisi = null;
  const pts = R.bilan.dalles.reduce((s, d) => s + d.points, 0), ha = R.bilan.dalles.reduce((s, d) => s + d.surface_m2, 0) / 1e4;
  $('#resume').textContent = `${R.source}, ${ha >= 100 ? nb(ha / 100, 1) + ' km²' : nb(ha, ha < 10 && ha % 1 ? 1 : 0) + ' ha'}, ${nb(pts)} points`;
  $('#exporter').hidden = false;
  traces.forEach(t => t.remove()); traces.clear();
  fond?.remove(); fond = null;
  $('#couches').replaceChildren(...R.couches.map(c => {
    const b = el('button', {type: 'button', title: c.aide, onclick: () => afficherCouche(c.id)},
      el('img', {src: `/api/couches/${c.id}.png?cote=240&v=${R.version}`, alt: ''}), c.titre);
    b.dataset.id = c.id;
    return b;
  }));
  carte.invalidateSize();
  cadrer();
  afficherCouche(couche);
  R.arbres.forEach(a => {
    const t = L.polygon(a.p.map(([x, y]) => pt(x, y)), {smoothFactor: 0.5}).addTo(carte);
    t.on('click', () => choisir(a.id)).bindTooltip(`${nb(a.h, 1)} m`, {sticky: true});
    traces.set(a.id, t);
    styler(a);
  });
  if (R.arbres.length) histogramme(); else $('#histo').replaceChildren();
  lister();
  fiabilite();
  // premier arbre montré : haut, mais avec un houppier de taille courante, donc bien isolé
  const premier = [...R.arbres].sort((a, b) => b.h - a.h).find(a => a.s >= 20 && a.s < 65 && a.h < 17) || R.arbres[0];
  choisir(premier?.id ?? null);
}

const dialogue = $('#dialogue');
const mode = enCours => { $('#form').hidden = enCours; $('#avance').hidden = !enCours; };
const attendre = ms => new Promise(f => setTimeout(f, ms));

async function suivre() {
  mode(true);
  if (!dialogue.open) dialogue.showModal();
  for (;;) {
    let e;
    try { e = await (await fetch('/api/etat')).json(); } catch { $('#etape').textContent = 'Connexion perdue, nouvel essai…'; await attendre(1500); continue; }
    if (e.phase === 'en_cours') {
      const b = $('#barre');
      if (e.total) { b.max = e.total; b.value = e.fait; } else b.removeAttribute('value');
      $('#etape').textContent = e.total ? `${nb(e.fait)} dalle${e.fait > 1 ? 's' : ''} sur ${nb(e.total)}` : e.message;
      await attendre(300);
    } else if (e.phase === 'erreur') {
      return echec(e.message);
    } else {
      try { await charger(); } catch (x) { return echec(x.message); }
      dialogue.close(); mode(false);
      return;
    }
  }
}

function echec(m) {
  mode(false);
  $('#erreur').textContent = m;
  if (!dialogue.open) dialogue.showModal();
}

async function envoyer(d) {
  $('#erreur').textContent = '';
  mode(true);
  $('#barre').removeAttribute('value');
  $('#etape').textContent = d.get('source') === 'fichiers' ? 'Copie des dalles…' : 'Démarrage…';
  if (!dialogue.open) dialogue.showModal();
  try {
    const r = await fetch('/api/traitements', {method: 'POST', body: d});
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      return echec(typeof j.detail === 'string' ? j.detail : 'Vérifiez les réglages, une valeur est hors limites.');
    }
  } catch { return echec('Le serveur ne répond pas. Vérifiez qu\'il est toujours lancé.'); }
  await suivre();
}

// ---------- formulaire
let fichiers = [];
const source = () => $('input[name=source]:checked').value;
const majSource = () => { $('#depot').hidden = source() !== 'fichiers'; $('#erreur').textContent = ''; };
const ajouter = l => {
  fichiers = [...l];
  $('#choisis').replaceChildren(...fichiers.map(f => el('li', {}, f.name, el('span', {textContent: f.size >= 1e8 ? `${nb(f.size / 1e9, 2)} Go` : `${nb(f.size / 1e6, 1)} Mo`}))));
  $('#erreur').textContent = '';
};
document.querySelectorAll('input[name=source]').forEach(i => i.onchange = majSource);
$('#fichiers').onchange = e => ajouter(e.target.files);
['dragenter', 'dragover'].forEach(n => $('#depot').addEventListener(n, e => { e.preventDefault(); $('#depot').classList.add('survol'); }));
['dragleave', 'drop'].forEach(n => $('#depot').addEventListener(n, e => { e.preventDefault(); $('#depot').classList.remove('survol'); }));
$('#depot').addEventListener('drop', e => ajouter(e.dataTransfer.files));
$('#form').onsubmit = e => {
  e.preventDefault();
  if (!$('#form').checkValidity()) return void ($('#erreur').textContent = 'Une valeur est hors limites : hauteur de 1 à 30 m, 1 à 64 dalles en parallèle.');
  if (source() === 'fichiers' && !fichiers.length) return void ($('#erreur').textContent = 'Ajoutez au moins une dalle LAS ou LAZ.');
  const d = new FormData(e.target);
  if (source() === 'fichiers') fichiers.forEach(f => d.append('fichiers', f));
  envoyer(d);
};
$('#nouveau').onclick = () => { mode(false); $('#erreur').textContent = ''; dialogue.showModal(); };
$('#fermer').onclick = () => dialogue.close();
dialogue.addEventListener('cancel', e => { if (!$('#avance').hidden) e.preventDefault(); });
$('#tri').onchange = lister;

// onglets : clic et flèches
const onglets = [...document.querySelectorAll('[role=tab]')];
const ouvrir = t => { onglets.forEach(o => { const oui = o === t; o.setAttribute('aria-selected', oui); o.tabIndex = oui ? 0 : -1; $('#' + o.getAttribute('aria-controls')).hidden = !oui; }); if (t.id === 't-arbres') dessiner(silhouette ? '' : 'Lecture des points…'); };
onglets.forEach((t, i) => { t.onclick = () => ouvrir(t); t.onkeydown = e => { if (e.key.startsWith('Arrow')) { const s = onglets[(i + 1) % 2]; ouvrir(s); s.focus(); } }; });

const ro = new ResizeObserver(() => { carte.invalidateSize(); if (silhouette) dessiner(); });
ro.observe($('#vue')); ro.observe($('aside'));

(async () => {
  const e = await (await fetch('/api/etat')).json();
  $('#opt-dossier').hidden = !e.dossier;
  if (e.phase === 'vide') { const d = new FormData(); d.append('source', 'demo'); await envoyer(d); }
  else if (e.phase === 'erreur') echec(e.message);
  else await suivre();
})();
