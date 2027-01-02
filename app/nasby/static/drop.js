/* The upload link's page (uploads.py): sends the chosen files one after another. */
(() => {
  const box = document.getElementById("drop"), list = document.getElementById("list"), input = document.getElementById("files"), who = document.getElementById("who");
  const area = box.querySelector(".drop"), queue = []; let busy = false;
  // A bigger file goes in pieces (upload_pieces.py): a tunnel takes no more than 100 MB in a request, and a connection that
  // breaks doesn't start a film over. What the connection or the NAS broke is tried again, a few seconds apart
  const PIECE = 64 * 1048576, TRIES = 3, WAIT = 3000, SILENT = 60000;
  const size = n => n > 1e9 ? (n / 1073741824).toFixed(1) + " GB" : n > 1e6 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
  function row(f) {
    const el = document.createElement("div"); el.className = "f";
    const nm = document.createElement("span"); nm.className = "grow nm"; nm.textContent = f.name;
    const sz = document.createElement("span"); sz.className = "muted"; sz.textContent = size(f.size);
    const st = document.createElement("span"); st.textContent = "Waiting"; st.className = "muted"; el.append(nm, sz, st); list.append(el); return st;
  }
  function send(f, st) {
    return new Promise(done => {
      const x = new XMLHttpRequest(), bar = document.createElement("progress"); bar.max = 1; bar.value = 0; st.textContent = ""; st.append(bar);
      x.open("PUT", `/u/${box.dataset.token}/file?name=${encodeURIComponent(f.name)}&who=${encodeURIComponent(who ? who.value.trim() : "")}`);
      x.upload.onprogress = e => { if (e.lengthComputable) bar.value = e.loaded / e.total; };
      const end = (ok, text) => { st.textContent = text; st.className = ok ? "ok" : "bad"; done(); };
      x.onload = () => { let d = ""; try { d = JSON.parse(x.responseText).detail || ""; } catch { /* plain */ } end(x.status < 300, x.status < 300 ? "Sent" : d || (x.status === 413 ? "Too big to send over this link's connection. Ask whoever sent you the link" : `Didn't go through (error ${x.status})`)); };
      // the browser says no more than that it failed, also when it's the file that couldn't be read: a folder was dropped, or it was moved away
      x.onerror = () => (f.size ? f.slice(0, 1) : f).arrayBuffer().then(() => end(false, "Didn't go through; check your connection"),
        () => end(false, "Couldn't be read here. If it's a folder, open it and choose the files in it"));
      x.send(f);
    });
  }
  /* one request; a piece's bytes are told as they go */
  function request(method, url, body, progress) {
    return new Promise(done => {
      const x = new XMLHttpRequest(); let quiet, gone = false;
      // nothing has gone for a minute: the connection is taken for broken. (Once it has all gone the NAS isn't hurried)
      const listen = () => { clearTimeout(quiet); if (!gone) quiet = setTimeout(() => x.abort(), SILENT); };
      x.open(method, url);
      if (typeof body === "string") x.setRequestHeader("Content-Type", "application/json");      // or the NAS won't read it
      if (progress) { x.upload.onprogress = e => { listen(); progress(e.loaded); }; x.upload.onload = () => { gone = true; clearTimeout(quiet); }; }
      x.onloadend = () => { clearTimeout(quiet); done(x); };
      listen(); x.send(body);
    });
  }
  const answered = x => { try { return JSON.parse(x.responseText) || {}; } catch { return {}; } };
  const again = x => x.status === 0 || (x.status >= 500 && x.status !== 507) || (x.status === 409 && /being sent a second time/.test(x.responseText));
  const time = s => s < 60 ? "under a minute left" : s < 3570 ? `about ${Math.round(s / 60)} min left` : `about ${Math.floor(Math.round(s / 60) / 60)} h ${Math.round(s / 60) % 60} min left`;
  async function tried(go, waiting) {
    for (let n = 0; ; n++) {
      const x = await go();
      if (n === TRIES || !again(x)) return x;
      waiting(); await new Promise(next => setTimeout(next, WAIT));
    }
  }
  async function sendPieces(f, st) {
    const bar = document.createElement("progress"), say = document.createElement("small"); bar.max = f.size; bar.value = 0;
    say.className = "muted"; say.style.cssText = "display:block;width:120px;font-size:12px"; st.textContent = ""; st.className = ""; st.append(bar, say);
    const url = `/u/${box.dataset.token}/pieces`, what = JSON.stringify({ name: f.name, who: who ? who.value.trim() : "", size: f.size, modified: f.lastModified });
    // the speed is that of the last seconds, and counts only what went just now
    let seen = [], moved = 0;
    const waiting = () => { seen = []; say.textContent = "Waiting for the connection…"; };
    const end = (ok, text) => { st.textContent = text; st.className = ok ? "ok" : "bad"; };
    const failed = async x => {
      const said = answered(x).detail;
      let text = (typeof said === "string" && said) || (x.status === 413 ? "Too big to send over this link's connection. Ask whoever sent you the link" : `Didn't go through (error ${x.status})`);
      if (!x.status) text = await f.slice(0, 1).arrayBuffer().then(() => "Didn't go through; check your connection", () => "Couldn't be read here. If it's a folder, open it and choose the files in it");
      end(false, text);
    };
    // asked again, the NAS says which pieces are still missing: also when what had arrived was lost on the way
    for (let round = 0; ; round++) {
      let x = await tried(() => request("POST", url, what), waiting);
      const s = answered(x);
      if (x.status !== 200 || !s.id || !s.left) return failed(x);
      const long = n => Math.min(s.piece, f.size - n * s.piece);
      let have = f.size - s.left.reduce((sum, n) => sum + long(n), 0);
      for (const n of s.left) {
        x = await tried(() => {
          let before = 0; bar.value = have;
          return request("PUT", `${url}/${encodeURIComponent(s.id)}/${n}`, f.slice(n * s.piece, n * s.piece + long(n)), loaded => {
            const now = Date.now(); moved += Math.max(0, loaded - before); before = loaded; bar.value = have + loaded;
            seen.push([now, moved]); seen = seen.filter(([at]) => at >= now - 8000);
            const [at, then] = seen[0], speed = now - at >= 3000 ? (moved - then) / (now - at) * 1000 : 0;
            say.textContent = speed ? `${size(speed)}/s · ${time((f.size - have - loaded) / speed)}` : "";
          });
        }, waiting);
        if (x.status === 200 && answered(x).done) return end(true, "Sent");
        if (x.status !== 200) break;
        have += long(n);
      }
      const lost = x.status === 409 && /What had arrived of that file/.test(x.responseText);
      if (round === TRIES && x.status === 200) return end(false, "Didn't all arrive. Choose the file again");
      if (round === TRIES || (x.status !== 200 && !lost)) return failed(x);
    }
  }
  async function run() { if (busy) return; busy = true; while (queue.length) { const [f, st] = queue.shift(); await (f.size > PIECE ? sendPieces : send)(f, st); } busy = false; }
  function add(files) {
    if (who && !who.value.trim()) { who.focus(); who.placeholder = "Please type your name first"; return; }
    for (const f of files) queue.push([f, row(f)]); run();
  }
  document.getElementById("pick").onclick = () => { if (who && !who.value.trim()) add([]); else input.click(); };
  input.onchange = () => { add([...input.files]); input.value = ""; };
  for (const t of ["dragenter", "dragover"]) area.addEventListener(t, e => { e.preventDefault(); area.classList.add("over"); });
  for (const t of ["dragleave", "drop"]) area.addEventListener(t, e => { e.preventDefault(); area.classList.remove("over"); });
  area.addEventListener("drop", e => add([...e.dataTransfer.files]));
  addEventListener("beforeunload", e => { if (busy) e.preventDefault(); });
})();
