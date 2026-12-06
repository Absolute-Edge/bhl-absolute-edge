'use strict';
// Słownik pól (#193): pole z dziennika → zdanie z jednostką dla operatorki gminy. Pole spoza słownika pokazujemy
// jako „inne dane”, nigdy jako surowy kod; surowe wartości są w „Szczegółach dla technika”.
// Dashboard nic tu nie liczy: tylko nazywa wartości, które dał kod GołąbAI. Brak wartości to „?”, nigdy 0.

// Pole tak/nie: [zdanie dla tak, zdanie dla nie]. Pole z liczbą: { l: etykieta, jm: jednostka } (jm '@' to godzina).
const POLA = {
  prad_z_sieci: ['jest prąd z sieci', 'brak prądu z sieci'],
  prad_sieciowy: ['jest prąd z sieci', 'brak prądu z sieci'],
  dystrybutor_dziala: ['dystrybutor działa', 'dystrybutor nie działa'],
  terminal_platniczy_dziala: ['terminal płatniczy działa', 'terminal płatniczy nie działa'],
  przylacze_agregatu: ['ma przyłącze agregatu', 'brak przyłącza agregatu'],
  lodowka_dziala: ['lodówka działa', 'lodówka nie działa'],
  chlodnia_dziala: ['chłodnia działa', 'chłodnia nie działa'],
  sklep_otwarty: ['sklep otwarty', 'sklep zamknięty'],
  woda_dziala: ['woda w kranach jest', 'brak wody w kranach'],
  pompownia_dziala: ['pompownia działa', 'pompownia stoi'],
  suw_dziala: ['stacja uzdatniania wody działa', 'stacja uzdatniania wody stoi'],
  agregat_podlaczony: ['agregat podłączony', 'agregat niepodłączony'],
  agregat_dziala: ['agregat działa', 'agregat nie działa'],
  agregat_dostepny: ['agregat do dyspozycji gminy', 'agregat niedostępny'],
  dostepny: ['patrol dostępny', 'patrol niedostępny'],
  krytyczny: ['zasób krytyczny', 'zasób niekrytyczny'],
  mobilny: ['agregat przewoźny', 'agregat stacjonarny'],
  paliwo_on_litry: { l: 'olej napędowy w zbiorniku', jm: 'l' },
  paliwo_pb_litry: { l: 'benzyna w zbiorniku', jm: 'l' },
  paliwo_litry: { l: 'paliwo w agregacie', jm: 'l' },
  paliwo_l: { l: 'paliwo w agregacie', jm: 'l' },
  moc_przylacza_kw: { l: 'moc przyłącza', jm: 'kW' },
  moc_wymagana_kw: { l: 'potrzebna moc', jm: 'kW' },
  moc_kw: { l: 'moc', jm: 'kW' },
  pojazdy_dostepne: { l: 'pojazdy do dyspozycji', jm: 'szt.' },
  moc_kw_min: { l: 'moc co najmniej', jm: 'kW' },
  agregat_kw: { l: 'agregat do dyspozycji', jm: 'kW' },
  transport_paliwa_l: { l: 'może przewieźć paliwa', jm: 'l' },
  temperatura_lodowki_c: { l: 'temperatura w lodówce', jm: '°C' },
  ludzie: { l: 'ludzi na miejscu', jm: 'os.' },
  ludzie_lezacy: { l: 'w tym leżących', jm: 'os.' },
  wolne_miejsca: { l: 'wolne miejsca', jm: '' },
  pacjenci_zalezni_od_pradu: { l: 'pacjenci zależni od prądu', jm: 'os.' },
  spalanie_l_h: { l: 'spalanie', jm: 'l/h' },
  pojemnosc_zbiornika_l: { l: 'zbiornik', jm: 'l' },
  zuzycie_na_h: { l: 'zużycie na godzinę', jm: '' },
  autonomia_h: { l: 'wystarczy na', jm: 'h' },
  ladownosc: { l: 'ładowność', jm: '' },
  czas_min: { l: 'przejazd', jm: 'min' },
  wyjazd: { l: 'wyjazd patrolu', jm: '@' },
  powrot: { l: 'powrót patrolu', jm: '@' },
  termin: { l: 'termin', jm: '@' },
  dostepny_od: { l: 'dostępny od', jm: '@' },
  dostepny_do: { l: 'dostępny do', jm: '@' },
  dostepne_od: { l: 'dostępne od', jm: '@' },
  dostepne_do: { l: 'dostępne do', jm: '@' },
};

// Pola, które opisują sam wpis (kiedy, kto, kanał), a nie stan: nie liczą się jako „inne dane”.
const META = new Set(['czas_pomiaru', 'id', 'jednostka', 'kanal', 'przekazal', 'typ', 'pole', 'wartosc', 'wiarygodnosc',
  'node', 'obiekt', 'wlasciciel', 'zrodlo', 'jm', 'zasob', 'kategoria', 'rodzaj', 'baza', 'ilosc', 'ilosc_oferowana', 'warunki']);

// Nazwy zasobów i sprzętu (wartości pól zasob, kategoria, rodzaj, co).
const ZASOBY = {
  agregat: 'agregat', paliwo: 'paliwo', ON: 'olej napędowy', PB: 'benzyna', on: 'olej napędowy', pb: 'benzyna',
  woda: 'woda', woda_butelkowana: 'woda butelkowana', zywnosc: 'żywność', chlod: 'chłód (lodówka)', leki: 'leki',
  miejsca: 'miejsca noclegowe', beczkowoz: 'beczkowóz', ciagnik: 'ciągnik', pojazd: 'pojazd', patrol: 'patrol',
  transport: 'transport paliwa', prad: 'prąd', zbiornik: 'zbiornik',
};
const resName = (code) => (code == null ? '?' : ZASOBY[code] || String(code).replace(/_/g, ' '));

// Jak fakt dotarł do gminy (origin_of z golab.events.origin: jak, podpisany, przyniosl).
const JAK = {
  pakiet: 'pakiet z pendrive’a', radio: 'meldunek radiowy', telefon: 'telefon', patrol: 'przez patrol',
  kurier: 'przez kuriera', osobiscie: 'wpis na miejscu', rejestr: 'rejestr gminy (Excel)',
};
const PEWNOSC = { wysoka: 'wysoka', srednia: 'średnia', niska: 'niska' };

function howText(skad) {
  if (!skad) return '?';
  const parts = [JAK[skad.jak] || 'inny kanał'];
  if (skad.podpisany) parts.push('podpisany ✓');
  if (skad.przyniosl && skad.przyniosl !== skad.kto) parts.push(`przekazał: ${skad.przyniosl}`);
  return parts.join(', ');
}

const certainty = (w) => h('span', { class: `pw pw-${w || 'niska'}` }, PEWNOSC[w] || 'niska');

function fmtValue(v, jm) {
  if (v == null || v === '?') return '?';
  if (jm === '@') return hhmm(v);
  return typeof v === 'number' ? num(v, jm) : `${v}${jm ? ` ${jm}` : ''}`;
}

// Jedno pole jako zdanie: „brak prądu z sieci”, „olej napędowy w zbiorniku: 8000 l”. null, gdy pola nie znamy.
function fieldText(pole, v, jm) {
  const d = POLA[pole];
  if (!d) return null;
  if (Array.isArray(d)) return v === true ? d[0] : v === false ? d[1] : `${d[0].replace(/^(jest |ma )/, '')}: ?`;
  return `${d.l}: ${fmtValue(v, jm || d.jm)}`;
}

// Etykieta i sama wartość osobno, np. do sprzecznych meldunków: „paliwo w agregacie” · „radio 53 l, telefon 60 l”.
function fieldLabel(pole) {
  const d = POLA[pole];
  return !d ? 'inne dane' : Array.isArray(d) ? d[0].replace(/^(jest |ma )/, '') : d.l;
}
function valueText(pole, v, jm) {
  const d = POLA[pole];
  if (Array.isArray(d) && typeof v === 'boolean') return v ? 'tak' : 'nie';
  return fmtValue(v, jm || d?.jm);
}
const KANAL = { radio: 'radio', telefon: 'telefon', patrol: 'patrol', osobiscie: 'osobiście', pakiet: 'pakiet', kurier: 'kurier' };

// Wszystkie znane pola wpisu w jednym zdaniu; nieznane jako „inne dane” (bez kodów).
function fieldsText(value) {
  const parts = [];
  let other = 0;
  for (const [k, v] of Object.entries(value || {})) {
    if (k.startsWith('_') || META.has(k)) continue;
    const t = fieldText(k, v);
    if (t) parts.push(t); else other++;
  }
  if (other) parts.push('inne dane');
  return parts.join(' · ');
}

const upper = (t) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const PLAN_STAN = { proposed: 'czeka na decyzję', approved: 'zatwierdzony', rejected: 'odrzucony' };
const between = (a, b) => (a || b ? ` (${a ? `od ${hhmm(a)}` : ''}${a && b ? ' ' : ''}${b ? `do ${hhmm(b)}` : ''})` : '');

// „Co” w Dzienniku: jedno zdanie o zdarzeniu z GET /api/zdarzenia ({type, subject, value}).
function sentence(e) {
  const v = e.value || {};
  switch (e.subject) {
    case 'stan_stacji': case 'stan_placowki': return upper(fieldsText(v)) || 'Stan bez wartości';
    case 'stan_szpitala': case 'zasoby_sluzby': case 'kurier':
      return upper(fieldText(v.pole, v.wartosc, v.jm) || 'inne dane');
    case 'zapas': return `Zapas: ${resName(v.zasob)}${v.ilosc == null && v.autonomia_h != null ? '' : v.ilosc == null ? ': poziom nieznany (brak odczytu)' : ` ${fmtValue(v.ilosc, v.jm)}`}${v.autonomia_h != null ? `, wystarczy na ${num(v.autonomia_h, 'h')}` : ''}`;
    case 'potrzeba': return `Potrzebuje: ${resName(v.kategoria)} ${fmtValue(v.ilosc, v.jm)}${v.moc_kw_min ? `, co najmniej ${num(v.moc_kw_min, 'kW')}` : ''}${v.termin ? `, do ${hhmm(v.termin)}` : ''}`;
    case 'oferta': return `Oferuje: ${resName(v.zasob)} ${fmtValue(v.ilosc_oferowana ?? v.ilosc, v.jm)}${v.moc_kw ? `, ${num(v.moc_kw, 'kW')}` : ''}${between(v.dostepne_od, v.dostepne_do)}`;
    case 'pojazd': return `Pojazd: ${resName(v.rodzaj)}${v.ladownosc ? `, ładowność ${fmtValue(v.ladownosc, v.jm)}` : ''}${between(v.dostepny_od, v.dostepny_do)}`;
    case 'agregat': return `Agregat ${num(v.moc_kw, 'kW')} (${v.obiekt || nameOf(v.node)}): paliwo ${fmtValue(v.paliwo_litry, 'l')}, spala ${fmtValue(v.spalanie_l_h, 'l/h')}`;
    case 'placowka_rejestr': return `W rejestrze gminy: ${v.nazwa || '?'}${v.ludzie != null ? `, ${num(v.ludzie, 'os.')}` : ''}`;
    case 'sluzba_rejestr': return `W rejestrze służb: ${v.nazwa || '?'}`;
    case 'zaleznosc': return `Zależność (${resName(v.rodzaj)}): ${v.opis || `${nameOf(v.od)} → ${nameOf(v.do)}`}`;
    case 'droga': { // zrodlo z rejestru dróg: „KPP, radio: powalone drzewo”, czyli przyczyna po dwukropku
      if (v.pole) return `Droga ${v.pole} ${v.wartosc ?? '?'}`;
      const why = String(v.zrodlo || '').split(': ')[1];
      return `Droga ${v.odcinek} ${v.stan || '?'}${why ? ` (${why})` : ''}`;
    }
    case 'import_pakietu': return `Wczytano pakiet od ${nameOf(v.od)}: ${v.dodane == null ? '? nowych wpisów' : plural(v.dodane, 'nowy wpis', 'nowe wpisy', 'nowych wpisów')}${v.podpisany ? ', podpisany ✓' : ', bez podpisu'}`;
    case 'plan_paliwowy': case 'plan_operacyjny': return `Plan ${v.id || '?'}: ${PLAN_STAN[v.status || 'proposed'] || v.status}${v.operator ? ` (${v.operator})` : ''}`;
    case 'wydanie': return `${e.type === 'dispatch' ? 'Wyjazd' : 'Dostarczono'}: ${resName(v.zasob)} ${fmtValue(v.ilosc, v.jm)}, ${nameOf(v.od)} → ${nameOf(v.do)}${v.operator ? `, polecił ${v.operator}` : ''}`;
    case 'tankowanie': return `Zatankowano agregat ${v.generator_id || '?'}: ${fmtValue(v.liters, 'l')}${v.operator ? `, polecił ${v.operator}` : ''}`;
    default:
      if (e.type === 'correction') return 'Poprawka: odrzucony odczyt (stary wpis zostaje w dzienniku)';
      return upper(fieldsText(v)) || 'Inne dane';
  }
}

// Kategoria wpisu dla filtra „Co”: Stan / Potrzeba / Oferta / Plan / Wydanie.
const CO_TYP = { status: 'stan', resource: 'oferta', offer: 'oferta', need: 'potrzeba', request: 'potrzeba', plan: 'plan', dispatch: 'wydanie', delivery: 'wydanie' };
