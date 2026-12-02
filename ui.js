"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const fmt = (v, n = 1) =>
  Number(v).toLocaleString("pt-BR", {
    minimumFractionDigits: n,
    maximumFractionDigits: n,
  });
const grana = (v) => "R$ " + fmt(v, v > 0 && v < 0.01 ? 4 : 2);
const hora = (ts) => new Date(ts * 1000).toLocaleTimeString("pt-BR");
const online = (d) => state.broker && d.status === "online";
const atual = (d) =>
  online(d) && d.ts && Date.now() / 1000 - d.ts < (d.real ? 660 : 10);
const watts = (d) => (atual(d) ? fmt(d.w) + " W" : "—");
let state,
  selected = "sala",
  page = "planta",
  edit = false,
  dragging = null,
  pause = false,
  busy = false,
  timer;
let alvo = "";
let hist = [],
  eventos = [],
  formAction,
  extraAction;
const byId = (i) => state.tomadas.find((d) => d.id === i);
const room = (i) => state.ambientes.find((r) => r.id === i);
const tipos = {
  sala: "Sala",
  quarto: "Quarto",
  cozinha: "Cozinha",
  escritorio: "Escritório",
  livre: "Livre",
};
const opts = (arr, id) =>
  arr
    .map(
      ([v, n]) =>
        '<option value="' +
        esc(v) +
        '" ' +
        (v === id ? "selected" : "") +
        ">" +
        esc(n) +
        "</option>",
    )
    .join("");
function notify(t) {
  $("#toast").textContent = t;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").textContent = ""), 3500);
}
async function request(url, data) {
  const r = await fetch(
    url,
    data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : {},
  );
  if (!r.ok) throw Error((await r.json()).erro || "Falha de comunicação.");
  return r.json();
}
async function send(rota, d) {
  await request("/api/" + rota, d);
  await refresh();
}
async function act(fn) {
  try {
    await fn();
  } catch (e) {
    notify(e.message);
  }
}
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    state = await request("/api/tomadas");
    if (!byId(selected)) selected = state.tomadas[0]?.id;
    render();
    if (page === "energia") await carregarGrafico();
    if (page === "mqtt" && !pause) {
      eventos = await request("/api/eventos");
      drawEvents();
    }
  } catch (e) {
    $("#conexao").textContent = "Painel desconectado";
    $("#conexao").className = "badge";
  } finally {
    busy = false;
  }
}
function render() {
  $("#local").textContent = $("#planName").textContent = state.ajustes.casa;
  $("#conexao").textContent = state.broker
    ? "● Broker online"
    : "Broker offline";
  $("#conexao").className = "badge" + (state.broker ? " live" : "");
  const en = state.energia.por.reduce((s, d) => s + d.kwh, 0);
  const carga = state.tomadas.filter(atual).reduce((s, d) => s + d.w, 0);
  const totalLigadas = state.tomadas.filter(
    (d) => online(d) && d.estado === "ON",
  ).length;
  const metrics = [
    ["Potência agora", fmt(carga, 1) + " W"],
    ["Energia hoje", fmt(en, 4) + " kWh"],
    ["Custo estimado hoje", grana(en * state.ajustes.tarifa)],
    ["Tomadas ligadas", totalLigadas + " / " + state.tomadas.length],
  ];
  $("#metrics").innerHTML = metrics
    .map(
      ([k, v]) =>
        '<div class="metric"><small>' +
        k +
        "</small><strong>" +
        v +
        "</strong></div>",
    )
    .join("");
  if (page === "planta") {
    if (!dragging) drawMap();
    drawDetail();
    drawList();
  } else if (page === "energia") {
    const select = $("#curveDevice");
    const html = opts(
      [["", "Casa inteira"], ...state.tomadas.map((d) => [d.id, d.nome])],
      alvo,
    );
    if (select.dataset.html !== html) {
      select.innerHTML = html;
      select.dataset.html = html;
    }
    $("#opLive").disabled = !alvo;
    if (!$("#dataGraf").value) $("#dataGraf").value = state.energia.hoje;
    drawEnergy();
  }
}
const furniture = {
  sala: '<rect x="9" y="15" width="68" height="27" rx="4"/><path d="M15 20h56v15H15z M42 20v15"/><rect x="28" y="52" width="33" height="17" rx="5"/><circle cx="84" cy="65" r="8"/>',
  quarto:
    '<rect x="12" y="10" width="63" height="63" rx="3"/><rect x="17" y="15" width="22" height="14" rx="3"/><rect x="45" y="15" width="22" height="14" rx="3"/><path d="M12 35h63"/><rect x="81" y="13" width="12" height="12" rx="2"/>',
  cozinha:
    '<path d="M8 13h78v16H25v37H8z"/><rect x="39" y="15" width="20" height="11" rx="3"/><circle cx="69" cy="20" r="4"/><circle cx="79" cy="20" r="4"/><rect x="44" y="44" width="36" height="18" rx="4"/>',
  escritorio:
    '<rect x="8" y="16" width="61" height="22" rx="3"/><rect x="26" y="18" width="26" height="10" rx="2"/><rect x="27" y="44" width="22" height="16" rx="6"/><circle cx="84" cy="64" r="8"/>',
  livre: "",
};
const U = 52,
  PAD = 9;
function drawMap() {
  const fills = {
    sala: "#e7eadd",
    quarto: "#eee4d9",
    cozinha: "#e1e9e1",
    escritorio: "#dfe9e9",
    livre: "#ecebe0",
  };
  let shapes = "";
  for (const r of state.ambientes) {
    const x = PAD + r.x * U,
      y = PAD + r.y * U,
      w = r.w * U,
      h = r.h * U;
    const scale = Math.min((w - 12) / 106, (h - 35) / 82, 1.8);
    shapes +=
      '<g data-room="' +
      esc(r.id) +
      '" transform="translate(' +
      x +
      " " +
      y +
      ')"><rect width="' +
      w +
      '" height="' +
      h +
      '" fill="' +
      fills[r.tipo] +
      '" stroke="#485e54" stroke-width="4"/>' +
      '<g transform="translate(8 30) scale(' +
      scale +
      ')" stroke="#97a79a" fill="#f5f4e9" stroke-width="1.4">' +
      (furniture[r.tipo] || "") +
      "</g>" +
      '<text x="10" y="22" class="roomname" font-size="16"><title>' +
      esc(r.nome) +
      "</title>" +
      esc(r.nome.slice(0, Math.max(8, Math.floor(w / 11)))) +
      "</text></g>";
  }
  for (const d of state.tomadas) {
    const r = room(d.ambiente);
    if (!r) continue;
    const x = PAD + (r.x + (r.w * d.x) / 100) * U,
      y = PAD + (r.y + (r.h * d.y) / 100) * U;
    const cor = !online(d)
      ? "#91675b"
      : d.estado === "ON"
        ? "#41834b"
        : "#4d675d";
    const leftSide = d.x > 65;
    const space = ((leftSide ? d.x : 100 - d.x) * r.w * U) / 100 - 20;
    const tag =
      online(d) && d.estado === "ON" && atual(d)
        ? Math.round(d.w) + " W"
        : d.nome;
    const length = Math.max(0, Math.floor((space - 9) / 6.2));
    const label =
      tag.length > length ? tag.slice(0, Math.max(0, length - 1)) + "…" : tag;
    const tagWidth = Math.max(26, Math.min(space, 9 + label.length * 6.2));
    const textTag =
      length < 3
        ? ""
        : '<g transform="translate(' +
          (leftSide ? -17 - tagWidth : 17) +
          ' -9)"><rect rx="5" width="' +
          tagWidth +
          '" height="19" fill="#fcfdf7" stroke="#b9c8b9"/><text x="' +
          tagWidth / 2 +
          '" y="13" text-anchor="middle" font-size="10" font-weight="650" fill="#395649">' +
          esc(label) +
          "</text></g>";
    shapes +=
      '<g class="pin" tabindex="0" role="button" aria-label="' +
      esc(d.nome) +
      '" data-pin="' +
      esc(d.id) +
      '" transform="translate(' +
      x +
      " " +
      y +
      ')"><title>' +
      esc(d.nome) +
      " · " +
      watts(d) +
      "</title>" +
      (selected === d.id
        ? '<circle r="19" fill="none" stroke="#21644c" stroke-width="2" stroke-dasharray="3 2"/>'
        : "") +
      textTag +
      '<circle r="14" fill="' +
      cor +
      '" stroke="#fff" stroke-width="2"/><path d="M-4 -6v5m8 -5v5m-10 0h12v1a6 6 0 0 1 -5 6v3" stroke="white" fill="none" stroke-width="2"/></g>';
  }
  $("#mapa").innerHTML =
    '<svg style="min-width:' +
    Math.min(state.grade.colunas * 30, 2000) +
    'px;max-height:none" viewBox="0 0 ' +
    (state.grade.colunas * U + 2 * PAD) +
    " " +
    (state.grade.linhas * U + 2 * PAD) +
    '"  aria-label="Planta com cômodos e tomadas"><defs><pattern id="grid" width="52" height="52" patternUnits="userSpaceOnUse" x="9" y="9"><path d="M52 0H0V52" fill="none" stroke="#9fae9d" stroke-width="1"/></pattern></defs><rect x="9" y="9" width="' +
    state.grade.colunas * U +
    '" height="' +
    state.grade.linhas * U +
    '" fill="url(#grid)" opacity="' +
    (edit ? 1 : 0.45) +
    '"/>' +
    shapes +
    "</svg>";
}
function coords(e) {
  const svg = $("#mapa svg"),
    p = svg.createSVGPoint();
  p.x = e.clientX;
  p.y = e.clientY;
  const q = p.matrixTransform(svg.getScreenCTM().inverse());
  return { x: (q.x - PAD) / U, y: (q.y - PAD) / U };
}
$("#mapa").onpointerdown = (e) => {
  const target = e.target.closest("[data-pin],[data-room]");
  if (!target) return;
  const id = target.dataset.pin || target.dataset.room;
  if (!edit) {
    if (target.dataset.pin) {
      selected = id;
      render();
    }
    return;
  }
  dragging = {
    id,
    pin: !!target.dataset.pin,
    start: coords(e),
    target,
    transform: target.getAttribute("transform"),
  };
  $("#mapa").setPointerCapture(e.pointerId);
};
$("#mapa").onpointermove = (e) => {
  if (!dragging) return;
  const q = coords(e),
    d = dragging;
  d.target.setAttribute(
    "transform",
    "translate(" +
      (q.x - d.start.x) * U +
      " " +
      (q.y - d.start.y) * U +
      ") " +
      d.transform,
  );
};
$("#mapa").onpointercancel = () => {
  dragging = null;
  drawMap();
};
$("#mapa").onpointerup = (e) => {
  if (!dragging) return;
  const q = coords(e),
    d = dragging;
  dragging = null;
  const dx = q.x - d.start.x,
    dy = q.y - d.start.y;
  drawMap();
  if (Math.hypot(dx, dy) < 0.12) {
    if (d.pin) {
      selected = d.id;
      render();
    } else roomForm(room(d.id));
    return;
  }
  if (d.pin) {
    const r = state.ambientes.find(
      (r) => q.x >= r.x && q.x < r.x + r.w && q.y >= r.y && q.y < r.y + r.h,
    );
    if (!r) {
      notify("Solte a tomada dentro de um cômodo.");
      return;
    }
    const clamp = (n) => Math.max(5, Math.min(95, Math.round(n)));
    act(() =>
      send("editar", {
        ...byId(d.id),
        ambiente: r.id,
        x: clamp(((q.x - r.x) * 100) / r.w),
        y: clamp(((q.y - r.y) * 100) / r.h),
      }),
    );
  } else {
    const r = room(d.id);
    act(() =>
      send("ambiente", {
        ...r,
        x: r.x + Math.round(dx),
        y: r.y + Math.round(dy),
      }),
    );
  }
};
$("#mapa").onkeydown = (e) => {
  if (e.key === "Enter" && e.target.dataset.pin) {
    selected = e.target.dataset.pin;
    render();
  }
};
function drawDetail() {
  const d = byId(selected);
  if (!d) return;
  $("#devTitle").textContent = d.nome;
  const status = !online(d)
    ? "Offline"
    : d.estado === "ON"
      ? "Ligada"
      : d.estado === "OFF"
        ? "Desligada"
        : "Sincronizando";
  const origem = d.real ? "medida" : "simulada";
  const pairs = [
    ["Origem", d.real ? "Tomada real · Tasmota" : "Simulador"],
    ...(d.real ? [["Conexão", d.diagnostico || "Aguardando comunicação"]] : []),
    ["Cômodo", room(d.ambiente)?.nome || "Sem posição"],
    ["Tensão " + origem, atual(d) ? fmt(d.v) + " V" : "—"],
    ["Corrente " + origem, atual(d) ? fmt(d.a, 3) + " A" : "—"],
    ["Potência " + origem, watts(d)],
  ];
  $("#detalhe").innerHTML =
    '<span class="badge ' +
    (online(d) ? "live" : "") +
    '">' +
    status +
    '</span> <span class="mono">' +
    esc(d.id) +
    "</span>" +
    pairs
      .map(
        ([k, v]) =>
          '<div class="pair"><span>' + k + "</span><b>" + esc(v) + "</b></div>",
      )
      .join("") +
    '<div class="actions"><button class="accent" data-toggle ' +
    (!online(d) || !["ON", "OFF"].includes(d.estado) ? "disabled" : "") +
    ">" +
    (d.estado === "ON" ? "Desligar" : "Ligar") +
    (d.programacao ? " e cancelar regra" : "") +
    '</button><button data-edit>Editar</button></div><button class="flat tiny" data-sim ' +
    (d.real ? "hidden" : "") +
    ">" +
    (d.ativo ? "Simular desconexão" : "Reconectar simulador") +
    "</button>" +
    controlesTempo(d);
}
$("#detalhe").onclick = (e) => {
  const d = byId(selected),
    b = e.target.closest("button");
  if (!b || !d) return;
  if (b.hasAttribute("data-timer")) return abrirTimer(d);
  if (b.hasAttribute("data-agenda")) return abrirAgenda(d);
  if (b.hasAttribute("data-cancelar"))
    return act(() => send("cancelar-programacao", { id: d.id }));
  if (b.hasAttribute("data-toggle"))
    act(() =>
      send("comando", { id: d.id, estado: d.estado === "ON" ? "OFF" : "ON" }),
    );
  if (b.hasAttribute("data-edit")) deviceForm(d);
  if (b.hasAttribute("data-sim"))
    act(() => send("simular", { id: d.id, ativo: d.ativo ? 0 : 1 }));
};
function drawList() {
  $("#lista").innerHTML = state.tomadas
    .map(
      (d) =>
        "<tr><td><b>" +
        esc(d.nome) +
        "</b></td><td>" +
        esc(room(d.ambiente)?.nome || "Sem posição") +
        "</td><td>" +
        (!online(d) ? "Offline" : d.estado === "ON" ? "Ligada" : "Desligada") +
        "</td><td>" +
        watts(d) +
        '</td><td><button data-id="' +
        esc(d.id) +
        '">Selecionar</button></td></tr>',
    )
    .join("");
}
$("#lista").onclick = (e) => {
  if (e.target.dataset.id) {
    selected = e.target.dataset.id;
    render();
    $("#devTitle").scrollIntoView({ block: "nearest" });
  }
};
function drawEnergy() {
  const kwh = new Map(state.energia.por.map((d) => [d.device, d.kwh]));
  const pontos = [...state.tomadas].sort(
    (a, b) => (kwh.get(b.id) || 0) - (kwh.get(a.id) || 0),
  );
  const maior = Math.max(0.000001, ...kwh.values());
  $("#ranking").innerHTML = pontos
    .map(
      (d) =>
        '<div class="rank"><b>' +
        esc(d.nome) +
        "</b><span>" +
        fmt(kwh.get(d.id) || 0, 4) +
        ' kWh</span></div><div class="bar"><i style="width:' +
        Math.round(((kwh.get(d.id) || 0) * 100) / maior) +
        '%"></i></div>',
    )
    .join("");
  const dias = new Map(state.energia.dias.map((d) => [d.dia, d.kwh]));
  let html = "";
  for (let j = 0; j < 7; j++) {
    const t = new Date(state.energia.hoje + "T12:00:00");
    t.setDate(t.getDate() - j);
    const key = [
      t.getFullYear(),
      String(t.getMonth() + 1).padStart(2, "0"),
      String(t.getDate()).padStart(2, "0"),
    ].join("-");
    const v = dias.get(key);
    html +=
      '<div class="pair"><span>' +
      t.toLocaleDateString("pt-BR", {
        weekday: "short",
        day: "2-digit",
        month: "2-digit",
      }) +
      "</span><b>" +
      (v === undefined
        ? "Sem leituras"
        : fmt(v, 4) + " kWh · " + grana(v * state.ajustes.tarifa)) +
      "</b></div>";
  }
  $("#dias").innerHTML = html;
}
function drawChart() {
  if (!hist.length) {
    $("#chart").textContent = "Aguardando a primeira medição desta tomada.";
    return;
  }
  const max = Math.max(1, ...hist.map((s) => s.w)) * 1.1,
    first = hist[0].ts,
    last = hist[hist.length - 1].ts;
  const pos = (s) => [
    56 + (490 * (s.ts - first)) / Math.max(1, last - first),
    160 - (134 * s.w) / max,
  ];
  let path = "",
    lines = "";
  hist.forEach((s, i) => {
    const [x, y] = pos(s);
    path +=
      (i === 0 || s.ts - hist[i - 1].ts > 10 ? "M" : "L") +
      x.toFixed(1) +
      " " +
      y.toFixed(1) +
      " ";
  });
  for (let j = 0; j < 4; j++) {
    const y = 160 - (j * 134) / 3;
    lines +=
      '<path d="M56 ' +
      y +
      'h490" stroke="#dbe5dc"/><text x="50" y="' +
      (y + 4) +
      '" text-anchor="end">' +
      fmt((max * j) / 3, 0) +
      "</text>";
  }
  const [x, y] = pos(hist[hist.length - 1]);
  $("#chart").innerHTML =
    '<svg viewBox="0 0 570 194" role="img" aria-label="Potência ao longo do tempo em watts"><g fill="#63746a" font-size="12">' +
    lines +
    '<text x="18" y="14">W</text><text x="55" y="185">' +
    hora(first) +
    '</text><text x="547" y="185" text-anchor="end">' +
    hora(last) +
    '</text></g><path d="' +
    path +
    '" fill="none" stroke="#267856" stroke-width="3"/><circle cx="' +
    x +
    '" cy="' +
    y +
    '" r="4" fill="#267856"/></svg>';
}
function drawEvents() {
  const tipo = $("#filtro").value;
  $("#trafego").innerHTML =
    eventos
      .filter((e) => !tipo || e.topic.endsWith("/" + tipo))
      .map(
        (e) =>
          "<tr><td>" +
          hora(e.ts) +
          "</td><td>" +
          esc(e.topic) +
          "</td><td>" +
          e.qos +
          "</td><td>" +
          esc(e.payload) +
          "</td></tr>",
      )
      .join("") ||
    '<tr><td colspan="4">Aguardando mensagens para este filtro.</td></tr>';
}
function field(
  k,
  label,
  val,
  {
    type = "text",
    min,
    max,
    step,
    wide = false,
    readonly = false,
    pattern,
  } = {},
) {
  return (
    '<label class="' +
    (wide ? "wide" : "") +
    '">' +
    label +
    '<input required name="' +
    k +
    '" type="' +
    type +
    '" value="' +
    esc(val) +
    '" ' +
    (min !== undefined ? 'min="' + min + '" ' : "") +
    (max !== undefined
      ? (type === "number" ? "max" : "maxlength") + '="' + max + '" '
      : "") +
    (step ? 'step="' + step + '" ' : "") +
    (pattern ? 'pattern="' + pattern + '" ' : "") +
    (readonly ? "readonly" : "") +
    "></label>"
  );
}
function select(k, label, items, val) {
  return (
    '<label class="wide">' +
    label +
    '<select name="' +
    k +
    '">' +
    opts(items, val) +
    "</select></label>"
  );
}
function dialog(title, fields, save, extra) {
  $("#modalTitle").textContent = title;
  $("#form .actions .accent").textContent = "Salvar";
  $("#fields").innerHTML = fields;
  $("#erro").textContent = "";
  formAction = save;
  extraAction = extra?.action;
  $("#extra").hidden = !extra;
  $("#extra").textContent = extra?.label || "";
  $("#modal").showModal();
}
$("#close").onclick = () => $("#modal").close();
$("#extra").onclick = () =>
  act(async () => {
    if (await extraAction()) $("#modal").close();
  });
$("#form").onsubmit = async (e) => {
  e.preventDefault();
  const d = Object.fromEntries(new FormData(e.target));
  for (const n of e.target.querySelectorAll("input[type=number]"))
    d[n.name] = n.valueAsNumber;
  try {
    await formAction(d);
    $("#modal").close();
    notify("Alterações salvas.");
  } catch (e) {
    $("#erro").textContent = e.message;
  }
};
function deviceForm(old, real = !!old?.real) {
  const fields =
    field("nome", "Equipamento", old?.nome || "", { wide: true, max: 60 }) +
    field("id", "Identificador MQTT", old?.id || "", {
      wide: true,
      max: 32,
      readonly: !!old,
      pattern: "[a-z0-9_\\-]{1,32}",
    }) +
    select(
      "ambiente",
      "Cômodo",
      [["", "Sem posição"], ...state.ambientes.map((r) => [r.id, r.nome])],
      old?.ambiente || "",
    ) +
    (real
      ? camposBroker(old?.real)
      : field("watts", "Carga nominal (W)", old?.watts || 100, {
          type: "number",
          min: 1,
          max: 5000,
          step: 0.1,
          wide: true,
        })) +
    field("x", "Posição horizontal (%)", old?.x ?? 50, {
      type: "number",
      min: 5,
      max: 95,
    }) +
    field("y", "Posição vertical (%)", old?.y ?? 50, {
      type: "number",
      min: 5,
      max: 95,
    }) +
    '<p class="hint">Na edição da planta, você também pode arrastar a tomada entre cômodos.</p>';
  dialog(
    old
      ? "Editar tomada"
      : real
        ? "Cadastrar tomada real"
        : "Cadastrar tomada virtual",
    fields,
    async (d) => {
      if (real) d.tls = Number(d.tls);
      await send(
        real ? (old ? "editar-real" : "real") : old ? "editar" : "tomadas",
        d,
      );
      selected = d.id;
      render();
    },
  );
}
function roomForm(old) {
  const { colunas, linhas } = state.grade;
  let start = { x: 0, y: 0, w: 2, h: 2 };
  if (!old) {
    busca: for (let y = 0; y <= linhas - 2; y++)
      for (let x = 0; x <= colunas - 2; x++) {
        if (
          !state.ambientes.some(
            (r) => x < r.x + r.w && x + 2 > r.x && y < r.y + r.h && y + 2 > r.y,
          )
        ) {
          start.x = x;
          start.y = y;
          break busca;
        }
      }
  }
  const r = old || start;
  const fields =
    field("nome", "Nome do cômodo", r.nome || "", { wide: true, max: 60 }) +
    select(
      "tipo",
      "Mobiliário da maquete",
      Object.entries(tipos),
      r.tipo || "livre",
    ) +
    field("x", "Coluna inicial", r.x, {
      type: "number",
      min: 0,
      max: colunas - 2,
    }) +
    field("y", "Linha inicial", r.y, {
      type: "number",
      min: 0,
      max: linhas - 2,
    }) +
    field("w", "Largura (quadrículas)", r.w, {
      type: "number",
      min: 2,
      max: colunas,
    }) +
    field("h", "Altura (quadrículas)", r.h, {
      type: "number",
      min: 2,
      max: linhas,
    }) +
    '<p class="hint">A grade tem ' +
    colunas +
    " colunas e " +
    linhas +
    " linhas. A posição 0, 0 fica no canto superior esquerdo.</p>";
  dialog(
    old ? "Editar cômodo" : "Adicionar cômodo",
    fields,
    (d) => send("ambiente", { ...d, id: old?.id }),
    old
      ? {
          label: "Remover cômodo",
          action: async () => {
            if (
              !confirm(
                "Remover este cômodo? Suas tomadas ficarão disponíveis em “Sem posição”.",
              )
            )
              return false;
            await send("remover-ambiente", { id: old.id });
            return true;
          },
        }
      : null,
  );
}
$("#nova").onclick = () => state && deviceForm();
$("#ajustes").onclick = () =>
  state &&
  dialog(
    "Ajustes da residência",
    field("casa", "Nome da residência", state.ajustes.casa, {
      wide: true,
      max: 60,
    }) +
      field("tarifa", "Tarifa estimada (R$/kWh)", state.ajustes.tarifa, {
        type: "number",
        min: 0,
        max: 100,
        step: 0.0001,
        wide: true,
      }) +
      '<p class="hint">A tarifa é aplicada ao consumo registrado, inclusive ao histórico. Use o valor da sua conta para personalizar a estimativa.</p>',
    (d) => send("ajustes", d),
  );
$("#editMode").onclick = () => {
  edit = !edit;
  $("#editor").hidden = !edit;
  $("#mapa").classList.toggle("edit", edit);
  $("#editMode").textContent = edit ? "Concluir edição" : "Editar planta";
  drawMap();
};
$("#novaReal").onclick = () => state && deviceForm(null, true);
$("#grade").onclick = () =>
  dialog(
    "Tamanho da grade",
    field("colunas", "Colunas", state.grade.colunas, {
      type: "number",
      min: 2,
      max: 64,
    }) +
      field("linhas", "Linhas", state.grade.linhas, {
        type: "number",
        min: 2,
        max: 64,
      }) +
      '<p class="hint">A ampliação acrescenta espaço à direita e abaixo da planta.</p>',
    (d) => send("grade", d),
  );
$("#newRoom").onclick = () => roomForm();
$("#clearPlan").onclick = () => {
  if (
    confirm(
      "Esvaziar a planta para desenhar a sua? Todos os cômodos serão removidos. Os cadastros das tomadas e as leituras serão preservados.",
    )
  )
    act(() => send("esvaziar", {}));
};
const pages = {
  planta: [
    "Planta da casa",
    "Controle as tomadas e acompanhe a carga de cada cômodo.",
  ],
  energia: [
    "Energia",
    "Consumo registrado, histórico de leituras e estimativa de custo.",
  ],
  mqtt: [
    "Monitor MQTT",
    "Inspecione as últimas 150 mensagens recebidas pelo painel.",
  ],
};
function navigate(p) {
  page = p;
  for (const k of Object.keys(pages)) $("#" + k).hidden = k !== page;
  document
    .querySelectorAll("[data-page]")
    .forEach((b) => b.classList.toggle("active", b.dataset.page === p));
  $("#titulo").textContent = pages[p][0];
  $("#sub").textContent = pages[p][1];
  $("#cadastros").hidden = p !== "planta";
  if (state) render();
  refresh();
}
$("#curveDevice").onchange = (e) => {
  alvo = e.target.value;
  if (!alvo && $("#periodo").value === "vivo") $("#periodo").value = "dia";
  filtrosAlterados();
};
$("#filtro").onchange = drawEvents;
$("#pause").onclick = () => {
  pause = !pause;
  $("#pause").textContent = pause ? "Retomar" : "Pausar";
  if (!pause) refresh();
};
document.querySelector("nav").onclick = (e) => {
  const b = e.target.closest("button");
  if (b) navigate(b.dataset.page);
};
iniciarFiltros();
navigate("planta");
setInterval(refresh, 1500);

function camposBroker(cfg) {
  const opcional = (k, rotulo, val, tipo = "text") =>
    '<label class="wide">' +
    rotulo +
    '<input autocomplete="off" name="' +
    k +
    '" type="' +
    tipo +
    '" value="' +
    esc(val) +
    '"></label>';
  return (
    '<p class="hint">Perfil Tasmota · um relé. A tomada precisa estar configurada em um broker acessível a este computador. Use o Topic individual e o FullTopic padrão.</p>' +
    field("host", "Endereço do broker (IP ou nome)", cfg?.host || "", {
      wide: true,
      max: 253,
    }) +
    field("porta", "Porta MQTT", cfg?.porta || 1883, {
      type: "number",
      min: 1,
      max: 65535,
    }) +
    select(
      "tls",
      "Transporte",
      [
        ["0", "MQTT (TCP)"],
        ["1", "MQTT com TLS"],
      ],
      String(cfg?.tls || 0),
    ) +
    field("topico", "Topic da tomada (ex.: bancada)", cfg?.topico || "", {
      wide: true,
      max: 128,
    }) +
    opcional("usuario", "Usuário do broker (opcional)", cfg?.usuario || "") +
    opcional(
      "senha",
      cfg ? "Senha (em branco mantém a atual)" : "Senha do broker (se exigida)",
      "",
      "password",
    )
  );
}
function iniciarFiltros() {
  const horas = Array.from({ length: 25 }, (_, i) => [
    String(i),
    String(i).padStart(2, "0") + ":00",
  ]);
  $("#de").innerHTML = opts(horas.slice(0, 24), "8");
  $("#ate").innerHTML = opts(horas.slice(1), "18");
  for (const id of ["periodo", "dataGraf", "de", "ate"])
    $("#" + id).onchange = filtrosAlterados;
}
function filtrosAlterados() {
  if (!$("#dataGraf").value) $("#dataGraf").value = state.energia.hoje;
  $("#chart").textContent = "Carregando leituras…";
  $("#chartFoot").textContent = "";
  refresh();
}
function queryGrafico() {
  return new URLSearchParams({
    id: alvo,
    periodo: $("#periodo").value,
    data: $("#dataGraf").value,
    de: $("#de").value,
    ate: $("#ate").value,
  }).toString();
}
async function carregarGrafico() {
  const periodo = $("#periodo").value,
    q = queryGrafico(),
    live = periodo === "vivo";
  $("#dataLabel").hidden = live;
  $("#deLabel").hidden = $("#ateLabel").hidden = periodo !== "horas";
  if (periodo === "horas" && +$("#de").value >= +$("#ate").value) {
    $("#chart").textContent = "Selecione uma hora final posterior à inicial.";
    $("#chartFoot").textContent = "";
    $("#csv").hidden = true;
    return;
  }
  $("#csv").hidden = false;
  $("#csv").href = live
    ? "/leituras.csv?id=" + encodeURIComponent(alvo)
    : "/leituras.csv?" + q;
  const dados = await request(
    live ? "/api/historico?id=" + encodeURIComponent(alvo) : "/api/serie?" + q,
  );
  if (q !== queryGrafico() || page !== "energia") return;
  if (live) {
    hist = dados;
    drawChart();
    $("#chartFoot").textContent = "Últimas 90 leituras · potência em W";
    return;
  }
  const buckets = dados.baldes;
  const total =
    fmt(dados.kwh, 4) + " kWh · " + grana(dados.kwh * state.ajustes.tarifa);
  const dataCurta = (x) => new Date(x).toLocaleDateString("pt-BR");
  const intervalo =
    periodo === "semana"
      ? dataCurta(dados.inicio) +
        " a " +
        new Date(new Date(dados.fim).getTime() - 1).toLocaleDateString("pt-BR")
      : dataCurta(dados.inicio);
  $("#chartFoot").textContent =
    intervalo +
    " · " +
    total +
    " · " +
    (periodo === "semana"
      ? "por dia"
      : periodo === "horas"
        ? "por 15 minutos"
        : "por hora") +
    (!alvo &&
    state.tomadas.some((d) => d.real) &&
    state.tomadas.some((d) => !d.real)
      ? " · inclui tomadas reais e virtuais"
      : "");
  if (!buckets.some((b) => b.kwh !== null)) {
    $("#chart").textContent = "Sem leituras neste período.";
    return;
  }
  const max = Math.max(0.000001, ...buckets.map((b) => b.kwh || 0)),
    small = max < 0.1;
  const f = small ? 1000 : 1,
    unit = small ? "Wh" : "kWh",
    step = 518 / buckets.length;
  let svg =
    '<svg viewBox="0 0 600 200" role="img" aria-label="Energia consumida por intervalo"><g font-size="11" fill="#52675f"><text x="8" y="14">' +
    unit +
    "</text>";
  for (let j = 0; j <= 3; j++) {
    const y = 163 - j * 46;
    svg +=
      '<path d="M60 ' +
      y +
      'h518" stroke="#dbe5dc"/><text x="55" y="' +
      (y + 4) +
      '" text-anchor="end">' +
      fmt((max * f * j) / 3, 2) +
      "</text>";
  }
  buckets.forEach((b, i) => {
    const x = 60 + i * step,
      h = ((b.kwh || 0) / max) * 138;
    if (b.kwh !== null)
      svg +=
        '<rect x="' +
        (x + step * 0.12) +
        '" y="' +
        (163 - Math.max(h, 2)) +
        '" width="' +
        step * 0.76 +
        '" height="' +
        Math.max(h, 2) +
        '" rx="2" fill="#247757"><title>' +
        esc(b.rotulo) +
        " · " +
        fmt(b.kwh * f, 4) +
        " " +
        unit +
        "</title></rect>";
    if (i % Math.ceil(buckets.length / 7) === 0)
      svg +=
        '<text x="' +
        (x + step * 0.5) +
        '" y="184" text-anchor="middle">' +
        esc(b.rotulo) +
        "</text>";
  });
  $("#chart").innerHTML = svg + "</g></svg>";
}

function controlesTempo(d) {
  const p = d.programacao;
  let descricao = "";
  if (p?.modo === "timer") {
    const faltam = Math.max(0, Math.ceil(p.fim - state.agora));
    const relogio = [
      Math.floor(faltam / 3600),
      Math.floor(faltam / 60) % 60,
      faltam % 60,
    ]
      .map((n) => String(n).padStart(2, "0"))
      .join(":");
    descricao = faltam
      ? "Timer · restam " + relogio
      : "Timer encerrado · aguardando confirmação de desligamento";
  } else if (p) {
    const data =
      p.modo === "diario"
        ? "Todos os dias"
        : p.data.split("-").reverse().join("/");
    descricao =
      data +
      " · " +
      p.ligar +
      " às " +
      p.desligar +
      (p.desligar < p.ligar ? " (+1 dia)" : "");
  }
  return (
    '<section class="tempo"><h3>Programação</h3>' +
    (p ? '<p role="timer">' + esc(descricao) + "</p>" : "") +
    "<div><button data-timer " +
    (online(d) ? "" : "disabled") +
    ">Timer</button> <button data-agenda>Agendar horário</button></div>" +
    (p
      ? '<button class="flat tiny" data-cancelar>Cancelar regra e manter estado</button>'
      : "") +
    "</section>"
  );
}
function avisoProgramacao(d) {
  return (
    '<p class="hint">Usa o horário do computador. Mantenha o projeto em execução.' +
    (d.programacao
      ? " Salvar substitui a programação atual desta tomada."
      : "") +
    "</p>"
  );
}
function abrirTimer(d) {
  dialog(
    "Timer · " + d.nome,
    field("quantidade", "Duração", 30, {
      type: "number",
      min: 1,
      max: 31536000,
    }) +
      select(
        "unidade",
        "Unidade",
        [
          ["60", "Minutos"],
          ["3600", "Horas"],
          ["1", "Segundos"],
        ],
        "60",
      ) +
      '<p class="hint">Liga ao iniciar e desliga quando a contagem termina.</p>' +
      avisoProgramacao(d),
    (form) =>
      send("programar", {
        id: d.id,
        modo: "timer",
        segundos: form.quantidade * Number(form.unidade),
      }),
  );
  $("#form .actions .accent").textContent = "Iniciar timer";
}
function abrirAgenda(d) {
  const p = d.programacao;
  dialog(
    "Agendar horário · " + d.nome,
    select(
      "modo",
      "Repetição",
      [
        ["diario", "Todos os dias"],
        ["unico", "Uma vez, em uma data"],
      ],
      p?.modo === "unico" ? "unico" : "diario",
    ) +
      field("data", "Data de início", p?.data || state.energia.hoje, {
        type: "date",
        wide: true,
      }) +
      field("ligar", "Ligar às", p?.ligar || "18:00", { type: "time" }) +
      field("desligar", "Desligar às", p?.desligar || "22:00", {
        type: "time",
      }) +
      '<p class="hint">Se o término vier antes do início, o desligamento ocorre no dia seguinte. Na regra diária, a tomada fica desligada fora do intervalo.</p>' +
      avisoProgramacao(d),
    (form) => send("programar", { ...form, id: d.id }),
  );
  const modo = $("#fields [name=modo]"),
    data = $("#fields [name=data]");
  const mudar = () => {
    data.disabled = modo.value === "diario";
    data.closest("label").hidden = data.disabled;
  };
  modo.onchange = mudar;
  mudar();
}
