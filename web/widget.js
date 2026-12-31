(function () {
  const script = document.currentScript;
  if (!script) return;

  const key = script.dataset.widgetKey;
  const apiUrl = (script.dataset.apiUrl || "").replace(/\/$/, "");
  if (!key || !apiUrl) return;

  function mount() {
  const root = document.createElement("div");
  root.id = "live-chat-widget-root";
  document.body.appendChild(root);
  const shadow = root.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = `
    * { box-sizing: border-box; font-family: Arial, sans-serif; }
    .launcher { position: fixed; right: 22px; bottom: 22px; border: 0; border-radius: 28px; padding: 14px 20px; color: #fff; cursor: pointer; font-size: 14px; box-shadow: 0 5px 22px #0002; z-index: 2147483000; }
    .panel { position: fixed; right: 22px; bottom: 84px; width: 340px; height: 470px; display: none; flex-direction: column; background: #fff; border-radius: 12px; box-shadow: 0 8px 35px #0003; overflow: hidden; z-index: 2147483000; border: 1px solid #e5e7eb; }
    .header { color:#fff; padding:14px 16px; font-weight:600; display:flex; justify-content:space-between; align-items:center; }
    .header button { background:transparent; border:0; color:#fff; font-size:20px; cursor:pointer; }
    .body { padding:14px; overflow:auto; flex:1; background:#f8fafc; }
    .field { margin-bottom:12px; } label { display:block; font-size:12px; color:#374151; margin-bottom:5px; }
    input, select, textarea { width:100%; border:1px solid #d1d5db; border-radius:6px; padding:9px; font-size:13px; background:#fff; }
    .primary { border:0; border-radius:6px; color:#fff; padding:10px 12px; cursor:pointer; width:100%; }
    .messages { display:flex; flex-direction:column; gap:8px; }
    .message { max-width:85%; border-radius:10px; padding:9px 11px; font-size:13px; line-height:1.4; white-space:pre-wrap; overflow-wrap:anywhere; }
    .visitor { align-self:flex-end; color:#fff; } .staff { align-self:flex-start; background:#fff; border:1px solid #e5e7eb; color:#111827; }
    .composer { display:flex; gap:8px; padding:10px; border-top:1px solid #e5e7eb; } .composer input { flex:1; min-width:0; } .composer button { border:0; padding:0 14px; border-radius:6px; color:#fff; cursor:pointer; }
    .small { color:#6b7280; font-size:12px; margin:0 0 12px; }
    .error { color:#b91c1c; font-size:12px; }
    @media (max-width:420px) { .panel { right:10px; left:10px; width:auto; bottom:78px; } .launcher { right:12px; bottom:12px; } }
  `;
  shadow.appendChild(style);

  const launcher = document.createElement("button");
  launcher.className = "launcher";
  launcher.textContent = "Chat with us";
  shadow.appendChild(launcher);

  const panel = document.createElement("section");
  panel.className = "panel";
  panel.innerHTML = '<div class="header"><span>Support</span><button aria-label="Close">×</button></div><div class="body"></div>';
  shadow.appendChild(panel);
  const header = panel.querySelector(".header");
  const body = panel.querySelector(".body");
  const closeButton = header.querySelector("button");

  let config = null;
  let conversationId = sessionStorage.getItem("livechat:" + key + ":conversation");
  let visitorToken = sessionStorage.getItem("livechat:" + key + ":token");
  let socket = null;
  let reconnectDelay = 1000;
  let messagesArea = null;
  let composer = null;
  let typingNote = null;
  let historyTimer = null;

  function api(path, options) {
    const settings = options || {};
    const headers = Object.assign({ "Content-Type": "application/json" }, settings.headers || {});
    return fetch(apiUrl + path, Object.assign({}, settings, { headers }));
  }

  function showError(container, message) {
    let error = container.querySelector(".error");
    if (!error) { error = document.createElement("p"); error.className = "error"; container.appendChild(error); }
    error.textContent = message;
  }

  function addMessage(message) {
    if (!messagesArea) return;
    const bubble = document.createElement("div");
    bubble.className = "message " + (message.sender_type === "visitor" ? "visitor" : "staff");
    if (message.sender_type === "visitor") bubble.style.background = config.theme_color;
    bubble.textContent = message.body;
    messagesArea.appendChild(bubble);
    body.scrollTop = body.scrollHeight;
  }

  async function loadHistory() {
    const response = await api("/api/widget/conversations/" + conversationId + "/messages", {
      headers: { Authorization: "Bearer " + visitorToken },
    });
    if (!response.ok) throw new Error("Could not load the conversation");
    const history = await response.json();
    messagesArea.innerHTML = "";
    history.forEach(addMessage);
  }

  function connectSocket() {
    if (!conversationId || !visitorToken) return;
    const wsUrl = apiUrl.replace(/^http/, "ws") + "/api/ws/visitor/" + conversationId + "?token=" + encodeURIComponent(visitorToken);
    socket = new WebSocket(wsUrl);
    socket.onopen = () => { reconnectDelay = 1000; };
    socket.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === "message") addMessage(data.message);
      if (data.type === "typing" && data.sender_type === "staff") {
        typingNote.textContent = "An agent is typing...";
        setTimeout(() => { typingNote.textContent = ""; }, 1800);
      }
    };
    socket.onclose = () => {
      if (conversationId && panel.style.display === "flex") {
        setTimeout(connectSocket, reconnectDelay);
        reconnectDelay = Math.min(reconnectDelay * 2, 10000);
      }
    };
  }

  function showChat() {
    body.innerHTML = "";
    const info = document.createElement("p");
    info.className = "small";
    info.textContent = "Our team will reply here. You can close this window and come back later.";
    body.appendChild(info);
    messagesArea = document.createElement("div");
    messagesArea.className = "messages";
    body.appendChild(messagesArea);
    typingNote = document.createElement("p");
    typingNote.className = "small";
    body.appendChild(typingNote);

    composer = document.createElement("form");
    composer.className = "composer";
    const input = document.createElement("input");
    input.placeholder = "Write a message...";
    input.maxLength = 2000;
    input.required = true;
    input.addEventListener("input", () => {
      if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "typing" }));
    });
    const send = document.createElement("button");
    send.type = "submit";
    send.textContent = "Send";
    send.style.background = config.theme_color;
    composer.append(input, send);
    composer.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      input.disabled = true;
      const clientId = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random());
      try {
        const response = await api("/api/widget/conversations/" + conversationId + "/messages", {
          method: "POST", headers: { Authorization: "Bearer " + visitorToken },
          body: JSON.stringify({ body: text, client_message_id: clientId }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Message could not be sent");
        if (!socket || socket.readyState !== WebSocket.OPEN) addMessage(result);
        input.value = "";
      } catch (error) { showError(body, error.message); }
      finally { input.disabled = false; input.focus(); }
    });
    panel.appendChild(composer);
    loadHistory().then(() => {
      connectSocket();
      if (historyTimer) clearInterval(historyTimer);
      historyTimer = setInterval(() => loadHistory().catch(() => {}), 7000);
    }).catch((error) => showError(body, error.message));
  }

  function renderPrechat() {
    body.innerHTML = "";
    const intro = document.createElement("p");
    intro.className = "small";
    intro.textContent = config.greeting;
    body.appendChild(intro);
    const form = document.createElement("form");
    const fields = config.form_enabled ? config.form_fields : [];
    const controls = {};
    const definitions = [{ name: "name", label: "Your name", type: "text", required: true }];
    fields.forEach((field) => definitions.push(field));
    if (!fields.some((field) => field.name === "email")) {
      definitions.push({ name: "email", label: "Email (optional)", type: "email", required: false });
    }

    definitions.forEach((field) => {
      const wrap = document.createElement("div");
      wrap.className = "field";
      const label = document.createElement("label");
      label.textContent = field.label + (field.required ? " *" : "");
      let control;
      if (field.type === "dropdown") {
        control = document.createElement("select");
        const empty = document.createElement("option"); empty.value = ""; empty.textContent = "Select one"; control.appendChild(empty);
        (field.options || []).forEach((option) => { const node = document.createElement("option"); node.value = option; node.textContent = option; control.appendChild(node); });
      } else if (field.type === "textarea") {
        control = document.createElement("textarea"); control.rows = 2;
      } else {
        control = document.createElement("input");
        control.type = field.type === "phone" ? "tel" : field.type;
      }
      control.required = !!field.required;
      controls[field.name] = control;
      wrap.append(label, control);
      form.appendChild(wrap);
    });

    const submit = document.createElement("button");
    submit.className = "primary";
    submit.textContent = "Start chat";
    submit.style.background = config.theme_color;
    form.appendChild(submit);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const answers = {};
      fields.forEach((field) => { answers[field.name] = controls[field.name].value.trim(); });
      const name = controls.name.value.trim();
      const email = controls.email ? controls.email.value.trim() : null;
      const phone = controls.phone ? controls.phone.value.trim() : null;
      try {
        submit.disabled = true;
        const response = await api("/api/widget/" + key + "/sessions", {
          method: "POST", body: JSON.stringify({ name, email: email || null, phone: phone || null, answers }),
        });
        const result = await response.json();
        if (!response.ok) {
          const errors = result.detail && result.detail.errors;
          throw new Error(Array.isArray(errors) ? errors.join(". ") : (result.detail || "Could not start chat"));
        }
        conversationId = result.conversation_id;
        visitorToken = result.visitor_token;
        sessionStorage.setItem("livechat:" + key + ":conversation", conversationId);
        sessionStorage.setItem("livechat:" + key + ":token", visitorToken);
        showChat();
      } catch (error) { showError(body, error.message); }
      finally { submit.disabled = false; }
    });
    body.appendChild(form);
  }

  async function openWidget() {
    panel.style.display = "flex";
    launcher.style.display = "none";
    try {
      if (!config) {
        const response = await api("/api/widget/" + key + "/config");
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Chat is unavailable");
        config = data;
      }
      header.querySelector("span").textContent = config.inbox_name || "Support";
      header.style.background = config.theme_color;
      if (conversationId && visitorToken) showChat();
      else renderPrechat();
    } catch (error) {
      body.innerHTML = "";
      showError(body, error.message);
    }
  }

  launcher.addEventListener("click", openWidget);
  closeButton.addEventListener("click", () => {
    panel.style.display = "none";
    launcher.style.display = "block";
    if (socket) socket.close();
    if (historyTimer) clearInterval(historyTimer);
  });

  api("/api/widget/" + key + "/config").then(async (response) => {
    if (!response.ok) throw new Error("Widget is disabled or the website is not allowed");
    config = await response.json();
    launcher.style.background = config.theme_color;
    launcher.title = config.inbox_name || "Chat with support";
    if (conversationId && visitorToken) header.style.background = config.theme_color;
  }).catch(() => { launcher.style.display = "none"; });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount, { once: true });
  } else {
    mount();
  }
})();
