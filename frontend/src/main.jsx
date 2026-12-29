import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');

async function api(path, options = {}) {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: 'include',
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = body.detail || message;
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new Error(message);
  }

  return response.json();
}

function ContactRow({ contact }) {
  const properties = contact.properties || {};
  const name = [properties.firstname, properties.lastname]
    .filter(Boolean)
    .join(' ');

  return (
    <tr>
      <td className="contact-name">{name || properties.email || '—'}</td>
      <td>{properties.company || '—'}</td>
      <td>{properties.phone || '—'}</td>
      <td>{contact.hubspot_id}</td>
      <td>
        <details>
          <summary className="properties-button">View</summary>
          <pre className="properties-preview">
            {JSON.stringify(properties, null, 2)}
          </pre>
        </details>
      </td>
    </tr>
  );
}

function App() {
  const [connected, setConnected] = useState(false);
  const [contacts, setContacts] = useState([]);
  const [status, setStatus] = useState(
    "Your contacts stay in this browser's separate demo session.",
  );
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);

  function showStatus(message, isError = false) {
    setStatus(message);
    setError(isError);
  }

  async function loadContacts() {
    const data = await api('/demo/contacts');
    setContacts(data.contacts);
  }

  async function syncContacts() {
    setBusy(true);
    showStatus('Syncing contacts from your connected HubSpot account…');
    try {
      const result = await api('/demo/sync', { method: 'POST' });
      await loadContacts();
      showStatus(`Sync complete. ${result.contacts_synced} contacts imported.`);
    } catch (syncError) {
      showStatus(syncError.message, true);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    let active = true;

    async function initialize() {
      const query = new URLSearchParams(window.location.search);
      if (query.has('error')) {
        showStatus('HubSpot authorization was cancelled. You can try again.', true);
        window.history.replaceState(null, '', '/demo');
      }

      try {
        await api('/demo/session');
        const demoStatus = await api('/demo/status');
        if (!active) {
          return;
        }

        setConnected(demoStatus.connected);
        if (demoStatus.connected) {
          await loadContacts();
          if (active) {
            showStatus(`Connected to HubSpot account ${demoStatus.hub_id}.`);
          }
        }

        if (query.get('connected') === '1') {
          setBusy(true);
          showStatus('Connected. Importing your contacts…');
          const result = await api('/demo/sync', { method: 'POST' });
          await loadContacts();
          if (active) {
            setConnected(true);
            showStatus(
              `Import complete. ${result.contacts_synced} contacts imported.`,
            );
            window.history.replaceState(null, '', '/demo');
          }
        }
      } catch (initializeError) {
        if (active) {
          showStatus(initializeError.message, true);
        }
      } finally {
        if (active) {
          setBusy(false);
        }
      }
    }

    initialize();
    return () => {
      active = false;
    };
  }, []);

  async function handleConnect() {
    if (connected) {
      await syncContacts();
      return;
    }

    setBusy(true);
    showStatus('Opening HubSpot authorization…');
    try {
      const result = await api('/demo/connect', { method: 'POST' });
      window.location.assign(result.authorization_url);
    } catch (connectError) {
      showStatus(connectError.message, true);
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="/demo" aria-label="Attendee workspace demo">
          <span className="brand-mark">E</span>
          <span>
            My<span className="brand-muted">Eventz</span>
          </span>
        </a>
        <span className="demo-label">
          <span className="status-dot" />
          Local demo
        </span>
      </header>

      <section className="intro">
        <p className="eyebrow">ATTENDEE WORKSPACE</p>
        <h1>
          Bring your contacts
          <br />
          to the event.
        </h1>
        <p className="subtitle">
          Connect a HubSpot account to securely import its contacts into this
          demo workspace.
        </p>
        <button
          className="connect-button"
          disabled={busy}
          onClick={handleConnect}
          type="button"
        >
          <span className="hubspot-mark" aria-hidden="true">
            h
          </span>
          <span>{connected ? 'Sync contacts' : 'Connect HubSpot'}</span>
          <span className="button-arrow" aria-hidden="true">
            →
          </span>
        </button>
        <p className={`status${error ? ' status-error' : ''}`} role="status">
          {status}
        </p>
      </section>

      <section className="contacts-section" aria-labelledby="contacts-title">
        <div className="section-heading">
          <div>
            <p className="eyebrow">YOUR IMPORT</p>
            <h2 id="contacts-title">Contacts</h2>
          </div>
          <span className="count-pill">
            {contacts.length} contact{contacts.length === 1 ? '' : 's'} shown
          </span>
        </div>

        {contacts.length === 0 ? (
          <div className="empty-state">
            <span className="empty-icon" aria-hidden="true">
              ↗
            </span>
            <strong>Your attendee list starts here</strong>
            <span>Connect HubSpot to see contacts from your account.</span>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Contact</th>
                  <th>Company</th>
                  <th>Phone</th>
                  <th>HubSpot ID</th>
                  <th>Properties</th>
                </tr>
              </thead>
              <tbody>
                {contacts.map((contact) => (
                  <ContactRow key={contact.hubspot_id} contact={contact} />
                ))}
              </tbody>
            </table>
            {contacts.length === 100 && (
              <p className="preview-note">
                Showing the first 100 contacts. All imported contacts are stored
                in PostgreSQL.
              </p>
            )}
          </div>
        )}
      </section>

      <footer>
        <span>MyEventz · HubSpot connection demo</span>
        <span>Contacts are imported into PostgreSQL</span>
      </footer>
    </main>
  );
}

createRoot(document.getElementById('root')).render(<App />);
