const BarkApi = (() => {
  let token = localStorage.getItem("tannbark_token") || "";

  function setToken(t) {
    token = t || "";
    if (token) localStorage.setItem("tannbark_token", token);
    else localStorage.removeItem("tannbark_token");
  }

  async function req(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (token) headers["X-Token"] = token;
    const res = await fetch(path, { ...opts, headers });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || data.detail || res.statusText);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  return {
    setToken,
    getToken: () => token,
    login: (username, password) =>
      req("/api/login", { method: "POST", body: JSON.stringify({ username, password }) }),
    logout: () => req("/api/logout", { method: "POST" }),
    me: () => req("/api/me"),
    meta: () => req("/api/meta"),
    dashboard: () => req("/api/dashboard"),
    species: () => req("/api/hides/species"),
    lots: (status) => req("/api/hides/lots" + (status ? `?status=${encodeURIComponent(status)}` : "")),
    lockLot: (id) => req(`/api/hides/lots/${id}/lock`, { method: "POST" }),
    vats: () => req("/api/vats"),
    pools: () => req("/api/pools"),
    poolOpen: (body) => req("/api/pools", { method: "POST", body: JSON.stringify(body) }),
    poolDetail: (id) => req(`/api/pools/${id}`),
    poolRelease: (id) => req(`/api/pools/${id}/release`, { method: "POST" }),
    pickleRuns: (poolId) =>
      req("/api/pickle/runs" + (poolId ? `?pool_id=${poolId}` : "")),
    pickleOpen: (body) => req("/api/pickle/runs", { method: "POST", body: JSON.stringify(body) }),
    pickleReading: (runId, body) =>
      req(`/api/pickle/runs/${runId}/readings`, { method: "POST", body: JSON.stringify(body) }),
    pickleClose: (runId) => req(`/api/pickle/runs/${runId}/close`, { method: "POST" }),
    recipes: (sealed) => {
      let q = "";
      if (sealed === true) q = "?sealed=true";
      if (sealed === false) q = "?sealed=false";
      return req("/api/liquor/recipes" + q);
    },
    recipeCreate: (body) => req("/api/liquor/recipes", { method: "POST", body: JSON.stringify(body) }),
    recipeSeal: (id, body) =>
      req(`/api/liquor/recipes/${id}/seal`, { method: "POST", body: JSON.stringify(body) }),
    seals: () => req("/api/liquor/seals"),
    batches: () => req("/api/tan/batches"),
    batchOpen: (body) => req("/api/tan/batches", { method: "POST", body: JSON.stringify(body) }),
    batchClose: (id, mode) =>
      req(`/api/tan/batches/${id}/close`, { method: "POST", body: JSON.stringify({ mode }) }),
    batchDetail: (id) => req(`/api/tan/batches/${id}`),
    gaugeList: () => req("/api/gauge/sessions"),
    gaugeRecord: (body) => req("/api/gauge/sessions", { method: "POST", body: JSON.stringify(body) }),
    bins: () => req("/api/bins"),
    binAssign: (id, body) =>
      req(`/api/bins/${id}/assign`, { method: "POST", body: JSON.stringify(body) }),
    cutOrders: () => req("/api/cut/orders"),
    cutCreate: (body) => req("/api/cut/orders", { method: "POST", body: JSON.stringify(body) }),
    cutShip: (id) => req(`/api/cut/orders/${id}/ship`, { method: "POST" }),
    ledger: (lotId) => req(`/api/hides/lots/${lotId}/ledger`),
    stubsPh: () => req("/api/stubs/ph"),
    stubsTemp: (vatCode) =>
      req("/api/stubs/bath-temp" + (vatCode ? `?vat_code=${encodeURIComponent(vatCode)}` : "")),
    handbook: () => req("/api/handbook"),
    // tannbark-10 · 停鼓登记 / 工段交接（停鼓转入闸）
    haltCards: (activeOnly) =>
      req("/api/halt/cards" + (activeOnly ? "?active_only=true" : "")),
    haltRegister: (body) => req("/api/halt/cards", { method: "POST", body: JSON.stringify(body) }),
    haltWithdraw: (id, note = "") =>
      req(`/api/halt/cards/${id}/withdraw`, { method: "POST", body: JSON.stringify({ note }) }),
    handoffBoard: () => req("/api/handoffs/board"),
    handoffs: (batchId) =>
      req("/api/handoffs" + (batchId ? `?batch_id=${encodeURIComponent(batchId)}` : "")),
    handoffCreate: (body) =>
      req("/api/handoffs", { method: "POST", body: JSON.stringify(body) }),
  };
})();