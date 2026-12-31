import React, { useEffect, useRef, useState } from 'react';

const API = '';

async function request(path, token, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(API + path, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || 'Request failed'));
  return data;
}

function Login({ onLogin }) {
  const [email, setEmail] = useState('admin@example.com');
  const [password, setPassword] = useState('ChangeMe123!');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const data = await request('/api/auth/login', null, { method: 'POST', body: JSON.stringify({ email, password }) });
      onLogin(data);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return <div className="login-wrap"><form className="login-card" onSubmit={submit}>
    <p className="eyebrow">LIVE CHAT SUPPORT</p><h1>Welcome back</h1><p className="muted">Sign in to your support workspace.</p>
    <label>Email<input value={email} onChange={e => setEmail(e.target.value)} type="email" required /></label>
    <label>Password<input value={password} onChange={e => setPassword(e.target.value)} type="password" required /></label>
    {error && <p className="error">{error}</p>}<button disabled={busy}>{busy ? 'Signing in...' : 'Sign in'}</button>
    <p className="muted tiny">Demo admin: admin@example.com / ChangeMe123!</p>
  </form></div>;
}

export default function App() {
  const [session, setSession] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem('support-session') || 'null'); } catch { return null; }
  });
  const [me, setMe] = useState(null);
  const [inboxes, setInboxes] = useState([]);
  const [agents, setAgents] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedInbox, setSelectedInbox] = useState('');
  const [targets, setTargets] = useState([]);
  const [targetId, setTargetId] = useState('');
  const [reply, setReply] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [typingFrom, setTypingFrom] = useState('');
  const [newInboxName, setNewInboxName] = useState('');
  const [newInboxUrl, setNewInboxUrl] = useState('http://localhost:8080/demo.html');
  const [newAgentName, setNewAgentName] = useState('');
  const [newAgentEmail, setNewAgentEmail] = useState('');
  const [newAgentPassword, setNewAgentPassword] = useState('Agent123!');
  const [newAgentMax, setNewAgentMax] = useState('100');
  const [newAgentAllInboxes, setNewAgentAllInboxes] = useState(true);
  const [newAgentInboxIds, setNewAgentInboxIds] = useState([]);
  const [editingAgentId, setEditingAgentId] = useState('');
  const [editAgentAllInboxes, setEditAgentAllInboxes] = useState(false);
  const [editAgentInboxIds, setEditAgentInboxIds] = useState([]);
  const [editAgentName, setEditAgentName] = useState('');
  const [editAgentMax, setEditAgentMax] = useState('100');
  const [editingInboxId, setEditingInboxId] = useState('');
  const [inboxSettingsText, setInboxSettingsText] = useState('');
  const [formText, setFormText] = useState('');
  const socketRef = useRef(null);
  const bottomRef = useRef(null);

  const token = session?.access_token;
  const isAdmin = me?.role === 'admin';

  function saveSession(data) {
    sessionStorage.setItem('support-session', JSON.stringify(data));
    setSession(data);
  }

  async function refreshBase() {
    const profile = await request('/api/me', token);
    setMe(profile);
    const inboxData = await request('/api/inboxes', token);
    setInboxes(inboxData);
    if (profile.role === 'admin') setAgents(await request('/api/agents', token));
    await loadConversations();
  }

  async function loadConversations() {
    const params = new URLSearchParams({ filter_by: filter });
    if (selectedInbox) params.set('inbox_id', selectedInbox);
    if (statusFilter) params.set('status', statusFilter);
    const data = await request('/api/conversations?' + params.toString(), token);
    setConversations(data);
    if (selected && !data.some(item => item.id === selected.id)) setSelected(null);
  }

  async function loadSelected(id) {
    const data = await request('/api/conversations/' + id, token);
    setSelected(data);
    await loadConversations();
    const candidates = await request('/api/transfer-targets?inbox_id=' + data.inbox_id, token);
    setTargets(candidates);
    setTargetId(data.assigned_to_id || '');
  }

  useEffect(() => {
    if (!token) return;
    refreshBase().catch(err => { setError(err.message); sessionStorage.removeItem('support-session'); setSession(null); });
  }, [token]);

  useEffect(() => {
    if (!token) return;
    loadConversations().catch(err => setError(err.message));
  }, [filter, selectedInbox, statusFilter]);

  useEffect(() => {
    if (!token || me?.role !== 'agent' || me?.status !== 'online') return;
    const timer = setInterval(() => {
      request('/api/agents/me/heartbeat', token, { method: 'POST' }).catch(() => {});
    }, 30000);
    return () => clearInterval(timer);
  }, [token, me?.role, me?.status]);

  useEffect(() => {
    if (!selected || !token) return;
    const poll = setInterval(() => loadSelected(selected.id).catch(() => {}), 7000);
    return () => clearInterval(poll);
  }, [selected?.id, token]);

  useEffect(() => {
    if (!selected || !token) return;
    if (socketRef.current) socketRef.current.close();
    const socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws/staff/${selected.id}?token=${encodeURIComponent(token)}`);
    socketRef.current = socket;
    socket.onmessage = async event => {
      const data = JSON.parse(event.data);
      if (data.type === 'message' || data.type === 'assignment_changed' || data.type === 'status_changed') {
        await loadSelected(selected.id);
        await loadConversations();
      }
      if (data.type === 'typing' && data.sender_type === 'visitor') {
        setTypingFrom('Visitor is typing...');
        setTimeout(() => setTypingFrom(''), 1800);
      }
    };
    return () => socket.close();
  }, [selected?.id, token]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [selected?.messages?.length]);

  async function setPresence(status) {
    try {
      await request('/api/agents/me/status?status=' + status, token, { method: 'PATCH' });
      setMe(old => ({ ...old, status }));
      setNotice(`You are now ${status}.`);
      await loadConversations();
    } catch (err) { setError(err.message); }
  }

  async function sendReply(event) {
    event.preventDefault();
    if (!reply.trim() || !selected) return;
    try {
      await request(`/api/conversations/${selected.id}/messages`, token, {
        method: 'POST', body: JSON.stringify({ body: reply.trim(), client_message_id: crypto.randomUUID() }),
      });
      setReply('');
      await loadSelected(selected.id);
    } catch (err) { setError(err.message); }
  }

  async function transfer() {
    if (!selected || !targetId) return;
    try {
      await request(`/api/conversations/${selected.id}/transfer`, token, {
        method: 'POST', body: JSON.stringify({ target_staff_id: targetId, note: '' }),
      });
      setNotice('Conversation transferred.');
      await loadSelected(selected.id); await loadConversations();
    } catch (err) { setError(err.message); }
  }

  async function changeStatus(status) {
    try {
      await request(`/api/conversations/${selected.id}/status`, token, { method: 'PATCH', body: JSON.stringify({ status }) });
      await loadSelected(selected.id); await loadConversations();
      setNotice(`Conversation marked ${status}.`);
    } catch (err) { setError(err.message); }
  }

  async function createInbox(event) {
    event.preventDefault();
    try {
      const inbox = await request('/api/inboxes', token, { method: 'POST', body: JSON.stringify({
        name: newInboxName, website_url: newInboxUrl, allowed_origins: [new URL(newInboxUrl).origin],
        greeting: 'Hello! How can we help?', theme_color: '#2563eb', auto_assign: true, enabled: true,
      }) });
      setInboxes(old => [...old, inbox]); setNewInboxName(''); setNotice('Inbox created.');
    } catch (err) { setError(err.message); }
  }

  async function toggleInbox(inbox) {
    try {
      const updated = await request('/api/inboxes/' + inbox.id, token, { method: 'PATCH', body: JSON.stringify({ enabled: !inbox.enabled }) });
      setInboxes(old => old.map(item => item.id === updated.id ? updated : item));
    } catch (err) { setError(err.message); }
  }

  function toggleId(list, setList, id) {
    setList(list.includes(id) ? list.filter(item => item !== id) : [...list, id]);
  }

  async function createAgent(event) {
    event.preventDefault();
    try {
      await request('/api/agents', token, { method: 'POST', body: JSON.stringify({
        name: newAgentName, email: newAgentEmail, password: newAgentPassword,
        max_open_chats: Number(newAgentMax),
        inbox_ids: newAgentAllInboxes ? [] : newAgentInboxIds,
        all_inboxes: newAgentAllInboxes,
      }) });
      setNewAgentName(''); setNewAgentEmail(''); setNewAgentMax('100');
      setNewAgentAllInboxes(true); setNewAgentInboxIds([]);
      setAgents(await request('/api/agents', token));
      setNotice('Agent created. Inbox access has been saved.');
    } catch (err) { setError(err.message); }
  }

  function editAgent(agent) {
    setEditingAgentId(agent.id);
    setEditAgentName(agent.name);
    setEditAgentAllInboxes(agent.all_inboxes);
    setEditAgentInboxIds(agent.inbox_ids || []);
    setEditAgentMax(String(agent.max_open_chats));
  }

  async function saveAgentAccess() {
    try {
      await request('/api/agents/' + editingAgentId, token, { method: 'PATCH', body: JSON.stringify({
        name: editAgentName,
        all_inboxes: editAgentAllInboxes,
        inbox_ids: editAgentAllInboxes ? [] : editAgentInboxIds,
        max_open_chats: Number(editAgentMax),
      }) });
      setAgents(await request('/api/agents', token));
      setEditingAgentId(''); setNotice('Agent access and chat limit updated.');
    } catch (err) { setError(err.message); }
  }

  async function saveInboxSettings(inboxId) {
    try {
      const values = JSON.parse(inboxSettingsText);
      const updated = await request('/api/inboxes/' + inboxId, token, {
        method: 'PATCH', body: JSON.stringify(values),
      });
      setInboxes(old => old.map(item => item.id === updated.id ? updated : item));
      setEditingInboxId(''); setNotice('Inbox settings saved.');
    } catch (err) { setError(err.message); }
  }

  async function saveForm(inboxId) {
    try {
      const config = JSON.parse(formText);
      await request(`/api/inboxes/${inboxId}/form`, token, { method: 'PUT', body: JSON.stringify(config) });
      setNotice('Pre-chat form saved. The widget reads this configuration without rebuilding.');
    } catch (err) { setError(err.message); }
  }

  function logout() {
    sessionStorage.removeItem('support-session');
    if (socketRef.current) socketRef.current.close();
    setSession(null); setMe(null); setSelected(null);
  }

  if (!token || !me) return <Login onLogin={saveSession} />;

  const activeInbox = selected && inboxes.find(item => item.id === selected.inbox_id);

  return <div className="app-shell">
    <header className="topbar">
      <div><span className="brand-mark">●</span><strong>Support Desk</strong><span className="top-sub">{isAdmin ? 'Admin workspace' : 'Agent workspace'}</span></div>
      <div className="top-actions">
        {!isAdmin && <select value={me.status || 'offline'} onChange={e => setPresence(e.target.value)}><option value="online">Online</option><option value="busy">Busy</option><option value="offline">Offline</option></select>}
        <span className="user-chip">{me.name} · {me.role}</span><button className="ghost" onClick={logout}>Log out</button>
      </div>
    </header>

    <div className="workspace">
      <aside className="sidebar">
        <div className="side-title">INBOXES</div>
        <button className={!selectedInbox ? 'side-item active' : 'side-item'} onClick={() => setSelectedInbox('')}>All conversations</button>
        {inboxes.map(inbox => <button key={inbox.id} className={selectedInbox === inbox.id ? 'side-item active' : 'side-item'} onClick={() => setSelectedInbox(inbox.id)}>{inbox.name}<span>{inbox.enabled ? '●' : '○'}</span></button>)}
        <div className="side-title filters-title">FILTERS</div>
        {['all', 'mine', 'unassigned'].map(value => <button key={value} className={filter === value ? 'side-item active' : 'side-item'} onClick={() => setFilter(value)}>{value === 'all' ? 'All accessible' : value === 'mine' ? 'Assigned to me' : 'Unassigned'}</button>)}
        <div className="side-foot"><a href="/demo.html" target="_blank" rel="noreferrer">Open demo website ↗</a><a href="/docs" target="_blank" rel="noreferrer">API docs ↗</a></div>
      </aside>

      <section className="conversation-list">
        <div className="list-heading"><div><h2>Conversations</h2><p className="muted">{conversations.length} recent chats</p></div><div className="list-tools"><select value={statusFilter} onChange={e => setStatusFilter(e.target.value)}><option value="">Any status</option><option value="open">Open</option><option value="pending">Pending</option><option value="resolved">Resolved</option></select><button className="icon-button" onClick={() => loadConversations()}>↻</button></div></div>
        {conversations.map(item => <button key={item.id} className={'conversation-row ' + (selected?.id === item.id ? 'selected' : '')} onClick={() => loadSelected(item.id).catch(err => setError(err.message))}>
          <div className="avatar">{(item.visitor_name || 'V').slice(0, 1).toUpperCase()}</div><div className="conversation-meta"><strong>{item.visitor_name}</strong><span>{item.visitor_email || 'No email supplied'}</span><small>{item.status} · {item.assigned_to_id ? 'Assigned' : 'Waiting for agent'}{item.unread_count ? ` · ${item.unread_count} unread` : ''}</small></div>
        </button>)}
        {!conversations.length && <div className="empty-small">No conversations yet.</div>}
      </section>

      <main className="main-panel">
        {error && <div className="alert error-box" onClick={() => setError('')}>{error} <button>×</button></div>}
        {notice && <div className="alert notice" onClick={() => setNotice('')}>{notice} <button>×</button></div>}
        {selected ? <>
          <div className="chat-heading"><div><h2>{selected.visitor_name}</h2><p>{selected.visitor_email || 'Visitor'} · {activeInbox?.name || 'Inbox'}</p></div><div className="chat-actions">
            <select value={targetId} onChange={e => setTargetId(e.target.value)}><option value="">Transfer to...</option>{targets.map(item => <option key={item.id} value={item.id}>{item.name} ({item.role})</option>)}</select><button className="secondary" onClick={transfer} disabled={!targetId}>Transfer</button>
            <select value={selected.status} onChange={e => changeStatus(e.target.value)}><option value="open">Open</option><option value="pending">Pending</option><option value="resolved">Resolved</option></select>
          </div></div>
          <div className="visitor-details"><span><b>Phone:</b> {selected.visitor_phone || '—'}</span><span><b>Pre-chat answers:</b> {Object.keys(selected.form_answers || {}).length ? JSON.stringify(selected.form_answers) : '—'}</span></div>
          <div className="message-list">
            {selected.messages?.map(message => <div key={message.id} className={'chat-message ' + (message.sender_type === 'staff' ? 'mine' : 'theirs')}><span>{message.sender_type === 'staff' ? 'You' : message.sender_type === 'system' ? 'Support' : selected.visitor_name}</span><p>{message.body}</p><small>{new Date(message.created_at).toLocaleTimeString()}</small></div>)}
            {typingFrom && <div className="typing-note">{typingFrom}</div>}
            {selected.events?.map((event, i) => <div className="timeline-event" key={i}>{event.type.replaceAll('_', ' ')} · {new Date(event.created_at).toLocaleString()}</div>)}
            <div ref={bottomRef} />
          </div>
          <form className="reply-box" onSubmit={sendReply}><input value={reply} onChange={e => setReply(e.target.value)} placeholder="Write a reply..." maxLength={2000} /><button disabled={!reply.trim()}>Send reply</button></form>
        </> : <div className="welcome-state"><div className="welcome-icon">✉</div><h2>Select a conversation</h2><p>Choose a chat from the list to view its history and reply.</p></div>}
      </main>

      {isAdmin && <aside className="admin-panel">
        <div className="admin-section"><h3>Inboxes</h3>
          {inboxes.map(inbox => <div className="inbox-card" key={inbox.id}><div><strong>{inbox.name}</strong><small>{inbox.enabled ? 'Enabled' : 'Disabled'}</small></div><button className="text-button" onClick={() => toggleInbox(inbox)}>{inbox.enabled ? 'Disable' : 'Enable'}</button>
            <textarea readOnly value={`<script src="${location.origin}/widget.js" data-widget-key="${inbox.public_key}" data-api-url="${location.origin}" async></script>`} onFocus={e => e.target.select()} />
            <button className="text-button" onClick={async () => { await navigator.clipboard.writeText(`<script src="${location.origin}/widget.js" data-widget-key="${inbox.public_key}" data-api-url="${location.origin}" async></script>`); setNotice('Widget snippet copied.'); }}>Copy snippet</button>
            <button className="text-button" onClick={async () => { const data = await request(`/api/inboxes/${inbox.id}/form`, token); setFormText(JSON.stringify(data, null, 2)); setSelectedInbox(inbox.id); setNotice('Edit the form JSON below, then save.'); }}>Edit pre-chat form</button>
            <button className="text-button" onClick={() => { setEditingInboxId(editingInboxId === inbox.id ? '' : inbox.id); setInboxSettingsText(JSON.stringify({ name: inbox.name, website_url: inbox.website_url, allowed_origins: inbox.allowed_origins, greeting: inbox.greeting, theme_color: inbox.theme_color, auto_assign: inbox.auto_assign, enabled: inbox.enabled }, null, 2)); }}>Edit inbox settings</button>
            {editingInboxId === inbox.id && <div className="edit-box"><textarea className="form-json" value={inboxSettingsText} onChange={e => setInboxSettingsText(e.target.value)} /><button className="text-button" onClick={() => saveInboxSettings(inbox.id)}>Save settings</button><button className="text-button" onClick={() => setEditingInboxId('')}>Cancel</button></div>}
          </div>)}
          <form className="mini-form" onSubmit={createInbox}><input value={newInboxName} onChange={e => setNewInboxName(e.target.value)} placeholder="New inbox name" required /><input value={newInboxUrl} onChange={e => setNewInboxUrl(e.target.value)} placeholder="Website URL" required /><button>Create inbox</button></form>
        </div>
        <div className="admin-section"><h3>Pre-chat form JSON</h3><textarea className="form-json" value={formText} onChange={e => setFormText(e.target.value)} placeholder="Choose an inbox and click Edit pre-chat form" /><button onClick={() => selectedInbox && saveForm(selectedInbox)} disabled={!selectedInbox}>Save form for selected inbox</button></div>
        <div className="admin-section"><h3>Agents</h3>{agents.map(agent => <div key={agent.id}>
          <div className="agent-row"><span>{agent.name}<small>{agent.status} · {agent.active ? 'active' : 'inactive'} · {agent.all_inboxes ? 'all inboxes' : `${agent.inbox_ids.length} inboxes`}</small></span>
            <div><button className="text-button" onClick={() => editAgent(agent)}>Edit</button>{agent.active ? <button className="text-button" onClick={async () => { try { await request('/api/agents/' + agent.id, token, { method: 'DELETE' }); setAgents(await request('/api/agents', token)); } catch (err) { setError(err.message); } }}>Deactivate</button> : <button className="text-button" onClick={async () => { try { await request('/api/agents/' + agent.id, token, { method: 'PATCH', body: JSON.stringify({ active: true, status: 'offline' }) }); setAgents(await request('/api/agents', token)); } catch (err) { setError(err.message); } }}>Activate</button>}</div>
          </div>
          {editingAgentId === agent.id && <div className="edit-box">
            <label className="tiny-label">Agent name<input value={editAgentName} onChange={e => setEditAgentName(e.target.value)} /></label>
            <label className="tiny-label">Maximum open chats<input value={editAgentMax} onChange={e => setEditAgentMax(e.target.value)} type="number" min="1" max="1000" /></label>
            <label className="check-line"><input type="checkbox" checked={editAgentAllInboxes} onChange={e => setEditAgentAllInboxes(e.target.checked)} /> All inboxes</label>
            {!editAgentAllInboxes && inboxes.map(inbox => <label className="check-line" key={inbox.id}><input type="checkbox" checked={editAgentInboxIds.includes(inbox.id)} onChange={() => toggleId(editAgentInboxIds, setEditAgentInboxIds, inbox.id)} /> {inbox.name}</label>)}
            <button className="text-button" onClick={saveAgentAccess}>Save access</button><button className="text-button" onClick={() => setEditingAgentId('')}>Cancel</button>
          </div>}
        </div>)}
          <form className="mini-form" onSubmit={createAgent}><input value={newAgentName} onChange={e => setNewAgentName(e.target.value)} placeholder="Agent name" required /><input value={newAgentEmail} onChange={e => setNewAgentEmail(e.target.value)} placeholder="Agent email" type="email" required /><input value={newAgentPassword} onChange={e => setNewAgentPassword(e.target.value)} type="password" required minLength="8" /><label className="tiny-label">Maximum open chats<input value={newAgentMax} onChange={e => setNewAgentMax(e.target.value)} type="number" min="1" max="1000" required /></label>
            <label className="check-line"><input type="checkbox" checked={newAgentAllInboxes} onChange={e => setNewAgentAllInboxes(e.target.checked)} /> All inboxes</label>
            {!newAgentAllInboxes && inboxes.map(inbox => <label className="check-line" key={inbox.id}><input type="checkbox" checked={newAgentInboxIds.includes(inbox.id)} onChange={() => toggleId(newAgentInboxIds, setNewAgentInboxIds, inbox.id)} /> {inbox.name}</label>)}
            <button>Add agent</button></form>
        </div>
      </aside>}
    </div>
  </div>;
}
