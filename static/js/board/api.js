// Cliente da API HTTP do tabuleiro. Na Fase 3 as mutações passam também a chegar por WebSocket.

export class ApiError extends Error {
  constructor(status, error) {
    super(error?.message || `Erro ${status}`);
    this.status = status;
    this.code = error?.code || "error";
    this.detail = error?.detail || {};
  }
}

export function createApi(base, csrf) {
  async function request(method, path, { json, form } = {}) {
    const headers = { "X-CSRFToken": csrf, Accept: "application/json" };
    let body;
    if (json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    } else if (form) {
      body = form;
    }
    let response;
    try {
      response = await fetch(base + path, { method, headers, body, credentials: "same-origin" });
    } catch {
      throw new ApiError(0, { code: "network", message: "Sem conexão com o servidor." });
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new ApiError(response.status, data.error);
    return data;
  }

  return {
    state: () => request("GET", "estado/"),
    uploadAsset(file, secret = false) {
      const form = new FormData();
      form.append("file", file);
      if (secret) form.append("secret", "1");
      return request("POST", "imagens/", { form });
    },
    deleteAsset: (id) => request("DELETE", `imagens/${id}/`),
    createMap: (payload) => request("POST", "mapas/", { json: payload }),
    updateMap: (id, payload) => request("PATCH", `mapas/${id}/`, { json: payload }),
    deleteMap: (id) => request("DELETE", `mapas/${id}/`),
    activateMap: (id) => request("POST", `mapas/${id}/ativar/`, { json: {} }),
    createItem: (payload) => request("POST", "itens/", { json: payload }),
    updateItem: (id, base_version, changes) =>
      request("PATCH", `itens/${id}/`, { json: { base_version, changes } }),
    adjustItem: (id, base_version, changes) =>
      request("POST", `itens/${id}/ajustar/`, { json: { base_version, changes } }),
    deleteItem: (id) => request("DELETE", `itens/${id}/`),
    duplicateItem: (id) => request("POST", `itens/${id}/duplicar/`),
    moveItem: (id, x, y, base_version) =>
      request("POST", `itens/${id}/mover/`, { json: { x, y, base_version } }),
    setConditions: (id, conditions, base_version) =>
      request("POST", `itens/${id}/condicoes/`, { json: { conditions, base_version } }),
    setImage: (id, asset_id, base_version) =>
      request("POST", `itens/${id}/imagem/`, { json: { asset_id, base_version } }),
  };
}
