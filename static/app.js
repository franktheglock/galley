const $ = (id) => document.getElementById(id);

const LOCAL_URL = "http://192.168.1.129:8084/v1";
const OR_URL = "https://openrouter.ai/api/v1";
const DEFAULTS = {
  local: { base_url: LOCAL_URL, model: "Qwen3.5-2B" },
  openrouter: { base_url: OR_URL, model: "qwen/qwen2.5-vl-32b-instruct" },
};

const state = {
  file: null,
  provider: "local",
  markdown: "",
  filename: "document.md",
  timer: null,
  t0: 0,
  byProvider: {
    local: { ...DEFAULTS.local, models: [] },
    openrouter: { ...DEFAULTS.openrouter, models: [] },
  },
};

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("on");
  setTimeout(() => el.classList.remove("on"), 2600);
}

function options() {
  return {
    provider: state.provider,
    base_url: $("base").value.trim(),
    model: $("model").value.trim(),
    api_key: $("key").value.trim(),
    concurrency: Number($("conc").value) || 5,
    dpi: Number($("dpi").value) || 144,
    jpeg_quality: 82,
    heal: $("heal").checked,
  };
}

function readSavedKey() {
  const standalone = localStorage.getItem("galley.api_key");
  if (standalone != null && standalone !== "") return standalone;
  try {
    const saved = JSON.parse(localStorage.getItem("galley") || "null");
    return saved?.api_key || "";
  } catch {
    return "";
  }
}

function restoreKey() {
  const key = readSavedKey();
  if (key) $("key").value = key;
}

function savePrefs() {
  const cur = options();
  const slot = state.byProvider[state.provider];
  if (cur.model) slot.model = cur.model;
  if (cur.base_url) slot.base_url = cur.base_url;
  localStorage.setItem("galley.api_key", cur.api_key);
  localStorage.setItem(
    "galley",
    JSON.stringify({
      provider: state.provider,
      api_key: cur.api_key,
      concurrency: cur.concurrency,
      dpi: cur.dpi,
      heal: cur.heal,
      byProvider: {
        local: {
          base_url: state.byProvider.local.base_url,
          model: state.byProvider.local.model,
        },
        openrouter: {
          base_url: OR_URL,
          model: state.byProvider.openrouter.model,
        },
      },
    })
  );
}

function fillModelSelect(models, selected) {
  const sel = $("model");
  const ids = [...models];
  if (selected && !ids.includes(selected)) ids.unshift(selected);
  sel.innerHTML = "";
  if (!ids.length) {
    const o = document.createElement("option");
    o.value = selected || "";
    o.textContent = selected || "No models yet";
    sel.appendChild(o);
    return;
  }
  ids.forEach((id) => {
    const o = document.createElement("option");
    o.value = id;
    o.textContent = id;
    sel.appendChild(o);
  });
  sel.value = selected && ids.includes(selected) ? selected : ids[0];
}

async function loadModels(p) {
  const slot = state.byProvider[p];
  const base =
    (p === "local" ? $("base").value.trim() : slot.base_url) || DEFAULTS[p].base_url;
  const model = slot.model || DEFAULTS[p].model;
  slot.base_url = base;
  slot.model = model;
  $("stat").textContent = p === "openrouter" ? "loading OpenRouter models" : "loading local models";
  try {
    const res = await fetch("/api/models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        provider: p,
        base_url: base,
        model,
        api_key: $("key").value.trim(),
        concurrency: Number($("conc").value) || 2,
        dpi: Number($("dpi").value) || 144,
        jpeg_quality: 82,
      }),
    });
    const body = await res.json().catch(() => ({}));
    if (res.ok) {
      slot.models = body.models || [];
      if (body.error) toast(body.error);
    } else {
      const detail = body.detail || res.statusText || `HTTP ${res.status}`;
      toast(`Model list failed: ${detail}`);
    }
  } catch (e) {
    toast(`Model list failed: ${e}`);
  }
  fillModelSelect(slot.models, slot.model);
  slot.model = $("model").value;
  $("stat").textContent = "idle";
}

async function setProvider(p) {
  if (state.provider && state.provider !== p) {
    state.byProvider[state.provider].model = $("model").value.trim();
    state.byProvider[state.provider].base_url = $("base").value.trim();
  }
  state.provider = p;
  $("p-local").setAttribute("aria-pressed", String(p === "local"));
  $("p-or").setAttribute("aria-pressed", String(p === "openrouter"));
  const slot = state.byProvider[p];
  if (p === "openrouter") {
    $("base").value = OR_URL;
    $("base").disabled = true;
  } else {
    $("base").disabled = false;
    $("base").value = slot.base_url || LOCAL_URL;
  }
  fillModelSelect(slot.models, slot.model);
  savePrefs();
  await loadModels(p);
  savePrefs();
}

$("p-local").onclick = () => setProvider("local");
$("p-or").onclick = () => setProvider("openrouter");
$("reload-models").onclick = () => loadModels(state.provider);

const drop = $("drop");
function takeFile(f) {
  if (!f) return;
  if (!f.name.toLowerCase().endsWith(".pdf")) {
    toast("That is not a PDF.");
    return;
  }
  state.file = f;
  $("filechip").textContent = `${f.name} · ${(f.size / 1024).toFixed(0)} KB`;
  $("go").disabled = false;
}

drop.onclick = () => $("file").click();
drop.onkeydown = (e) => {
  if (e.key === "Enter" || e.key === " ") $("file").click();
};
$("file").onchange = (e) => takeFile(e.target.files[0]);
["dragenter", "dragover"].forEach((ev) => {
  drop.addEventListener(ev, (e) => {
    e.preventDefault();
    drop.classList.add("hot");
  });
});
["dragleave", "drop"].forEach((ev) => {
  drop.addEventListener(ev, (e) => {
    e.preventDefault();
    drop.classList.remove("hot");
  });
});
drop.addEventListener("drop", (e) => takeFile(e.dataTransfer.files[0]));

function startClock() {
  state.t0 = performance.now();
  clearInterval(state.timer);
  state.timer = setInterval(() => {
    $("clock").textContent = ((performance.now() - state.t0) / 1000).toFixed(1) + "s";
  }, 80);
}

function stopClock() {
  clearInterval(state.timer);
  $("clock").textContent = ((performance.now() - state.t0) / 1000).toFixed(1) + "s";
}

function pageEl(i) {
  return document.querySelector(`.page[data-i="${i}"]`);
}

function renderThumbs(thumbs) {
  const film = $("film");
  film.innerHTML = "";
  thumbs.forEach((b64, i) => {
    const el = document.createElement("div");
    el.className = "page";
    el.dataset.i = String(i);
    el.innerHTML = `<img alt="page ${i + 1}" src="data:image/jpeg;base64,${b64}" /><span class="tab">${String(i + 1).padStart(2, "0")}</span>`;
    film.appendChild(el);
  });
}

function fcelToGfm(text) {
  if (!text || !/<fcel>/i.test(text)) return text;
  text = text.replace(/<nl>/gi, "\n");
  const lines = text.split("\n");
  const out = [];
  let buf = [];
  const cells = (line) => {
    const parts = line.split(/<fcel>/i);
    return (line.trim().toLowerCase().startsWith("<fcel>") ? parts.slice(1) : parts).map((p) => p.trim());
  };
  const flush = () => {
    if (!buf.length) return;
    const rows = buf.map(cells).filter((r) => r.length);
    buf = [];
    if (!rows.length) return;
    const width = Math.max(...rows.map((r) => r.length));
    const pad = (r) => r.concat(Array(width - r.length).fill(""));
    const esc = (c) => c.replace(/\|/g, "\\|").replace(/\n/g, " ");
    const header = pad(rows[0]);
    out.push("| " + header.map(esc).join(" | ") + " |");
    out.push("| " + Array(width).fill("---").join(" | ") + " |");
    rows.slice(1).forEach((r) => {
      out.push("| " + pad(r).map(esc).join(" | ") + " |");
    });
  };
  for (const line of lines) {
    if (/<fcel>/i.test(line)) buf.push(line);
    else if (!line.trim() && buf.length) continue;
    else {
      flush();
      out.push(line);
    }
  }
  flush();
  return out.join("\n");
}

function setView(mode) {
  $("stage").dataset.view = mode;
  $("v-preview").setAttribute("aria-pressed", String(mode === "preview"));
  $("v-raw").setAttribute("aria-pressed", String(mode === "raw"));
}
$("v-preview").onclick = () => setView("preview");
$("v-raw").onclick = () => setView("raw");

let mdFrame = 0;
function setMd(text, live) {
  const scroller = $("proof-scroll");
  const stick =
    scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48;
  text = live ? text || "" : fcelToGfm(text || "");
  state.markdown = text;
  $("md").textContent = text;
  const paint = () => {
    mdFrame = 0;
    try {
      $("preview").innerHTML = marked.parse(fcelToGfm(text || ""), { gfm: true });
    } catch {
      $("preview").textContent = text;
    }
    if (stick) scroller.scrollTop = scroller.scrollHeight;
  };
  if (live) {
    if (!mdFrame) mdFrame = requestAnimationFrame(paint);
    return;
  }
  paint();
}

$("copy").onclick = async () => {
  if (!state.markdown) return;
  await navigator.clipboard.writeText(state.markdown);
  toast("Copied Markdown");
};

$("dl").onclick = () => {
  if (!state.markdown) return;
  const blob = new Blob([state.markdown], { type: "text/markdown" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = state.filename;
  a.click();
  URL.revokeObjectURL(a.href);
};

$("go").onclick = async () => {
  if (!state.file) return;
  $("go").disabled = true;
  $("stat").textContent = "rasterizing";
  setMd("");
  startClock();

  const fd = new FormData();
  fd.append("file", state.file);
  fd.append("options", JSON.stringify(options()));

  const res = await fetch("/api/convert", { method: "POST", body: fd });
  if (!res.ok || !res.body) {
    $("stat").textContent = "failed";
    $("go").disabled = false;
    stopClock();
    toast("Convert request failed");
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  const pages = [];

  const handle = (event, data) => {
    if (event === "pages") {
      renderThumbs(data.thumbs);
      $("stat").textContent = `${data.total} pages · render ${data.render_ms}ms`;
    }
    if (event === "page-start") {
      pageEl(data.index)?.classList.add("busy");
      if (pages[data.index] == null) pages[data.index] = "";
      $("stat").textContent = `reading page ${data.page}`;
    }
    if (event === "page-delta") {
      pages[data.index] = (pages[data.index] || "") + data.text;
      setMd(pages.map((p) => p || "").join("\n\n"), true);
      $("stat").textContent = `reading page ${data.page}`;
    }
    if (event === "page-done") {
      const el = pageEl(data.index);
      el?.classList.remove("busy");
      el?.classList.add("done");
      pages[data.index] = data.markdown;
      setMd(pages.filter((p) => p != null && p !== "").join("\n\n"));
    }
    if (event === "page-error") {
      const el = pageEl(data.index);
      el?.classList.remove("busy");
      el?.classList.add("err");
      toast(`Page ${data.page} failed`);
    }
    if (event === "error") {
      $("stat").textContent = "failed";
      toast(data.message);
    }
    if (event === "heal-start") {
      $("stat").textContent = "healing markdown";
      if (data.markdown) setMd(data.markdown);
      state._heal = "";
    }
    if (event === "heal-delta") {
      state._heal = (state._heal || "") + data.text;
      setMd(state._heal, true);
      $("stat").textContent = "healing markdown";
    }
    if (event === "heal-done") {
      if (data.markdown) setMd(data.markdown);
      $("stat").textContent = data.skipped ? "heal skipped" : "healed";
    }
    if (event === "complete") {
      setMd(data.markdown);
      state.filename = data.filename;
      $("stat").textContent =
        data.errors?.length
          ? `done with ${data.errors.length} error(s)`
          : `done · ${data.pages} pages · ${(data.elapsed_ms / 1000).toFixed(1)}s`;
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const chunks = buf.split("\n\n");
    buf = chunks.pop() || "";
    for (const chunk of chunks) {
      const lines = chunk.split("\n");
      let event = "message";
      let payload = "";
      for (const line of lines) {
        if (line.startsWith("event: ")) event = line.slice(7).trim();
        if (line.startsWith("data: ")) payload += line.slice(6);
      }
      if (payload) handle(event, JSON.parse(payload));
    }
  }

  stopClock();
  $("go").disabled = false;
};

["base", "model", "conc", "dpi", "heal"].forEach((id) => {
  $(id).addEventListener("change", savePrefs);
});
$("key").addEventListener("input", savePrefs);
$("key").addEventListener("change", async () => {
  savePrefs();
  if (state.provider === "openrouter") await loadModels("openrouter");
});
$("base").addEventListener("change", async () => {
  if (state.provider === "local") {
    state.byProvider.local.base_url = $("base").value.trim();
    await loadModels("local");
  }
});

async function boot() {
  restoreKey();
  try {
    const d = await fetch("/api/defaults").then((r) => r.json());
    if (d.base_url) state.byProvider.local.base_url = d.base_url;
    if (d.model) state.byProvider.local.model = d.model;
    if (d.api_key && !readSavedKey()) $("key").value = d.api_key;
    if (d.concurrency) $("conc").value = d.concurrency;
    if (d.dpi) $("dpi").value = d.dpi;
  } catch {
    /* ignore */
  }
  restoreKey();
  try {
    const saved = JSON.parse(localStorage.getItem("galley") || "null");
    if (saved) {
      restoreKey();
      if (saved.concurrency) $("conc").value = saved.concurrency;
      if (saved.dpi) $("dpi").value = saved.dpi;
      if (typeof saved.heal === "boolean") $("heal").checked = saved.heal;
      const loc = saved.byProvider?.local;
      if (loc?.base_url) state.byProvider.local.base_url = loc.base_url;
      if (loc?.model) state.byProvider.local.model = loc.model;
      else if (saved.model && (saved.provider || "local") === "local") {
        state.byProvider.local.model = saved.model;
        if (saved.base_url) state.byProvider.local.base_url = saved.base_url;
      }
      const or = saved.byProvider?.openrouter;
      if (or?.model) state.byProvider.openrouter.model = or.model;
      else if (saved.model && saved.provider === "openrouter") {
        state.byProvider.openrouter.model = saved.model;
      }
      await setProvider(saved.provider || "local");
      restoreKey();
      setTimeout(restoreKey, 50);
      setTimeout(restoreKey, 300);
      return;
    }
  } catch {
    /* ignore */
  }
  await setProvider("local");
  restoreKey();
  setTimeout(restoreKey, 50);
  setTimeout(restoreKey, 300);
}

window.addEventListener("beforeunload", savePrefs);
boot();
