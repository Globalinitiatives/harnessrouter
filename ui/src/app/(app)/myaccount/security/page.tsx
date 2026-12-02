// /myaccount/security — the credentials you hold, and the one irreversible thing you can do.
//
// WHY THIS IS ITS OWN PAGE. /account and /profile each held part of this, and the split put both
// halves here: changing a password and deleting an account are not "profile" fields, they are
// credentials, and burying an irreversible action beside a read-only display name is how someone
// deletes the wrong thing. The identity you ARE is on /myaccount/overview; what you HOLD is here.
//
// EVERY OPERATION IS CARRIED OVER UNCHANGED, from the two pages this replaces:
//
//   change password  ->  PUT /api/selfhost/profile  (current password required)
//   delete account   ->  deleteAccount() from @/lib/auth, then logout and replace to /login
//
// The console RESTARTS to pick up new credentials — the sign-in gate reads them only at start-up —
// so a save waits for the server to answer again instead of firing a request into a closed port and
// reporting a failure for something that worked. That behaviour is preserved verbatim because
// getting it wrong looks identical to a broken save.
'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

import { getSession, changePassword, deleteAccount, logout } from '@/lib/auth';
import { SELF_HOSTED } from '@/lib/edition';

/** Exactly the fields this page reads from `/api/selfhost/profile`. */
interface Profile { user: string; gated: boolean; usingDefaultPassword: boolean }

export default function MyAccountSecurityPage() {
  const router = useRouter();
  const session = getSession();
  const email = session?.member?.email ?? '';

  /** The username, from the same `/api/selfhost/profile` read the old /profile page used.
   *
   *  §31 NOTE: the route split nearly lost this. /profile changed the username AND the password in
   *  one PUT, and moving its form to a page called "Security" made the username look like identity
   *  data — so it was about to become read-only on /myaccount/overview while nothing in any gate
   *  complained. The username is a CREDENTIAL (it is half of what you sign in with) and the gateway
   *  still accepts it in the same request, so it belongs here after all. */
  const [profile, setProfile] = useState<Profile | null>(null);
  const [username, setUsername] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [err, setErr] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);

  // ── the delete confirmation ─────────────────────────────────────────────────────
  const [delOpen, setDelOpen] = useState(false);
  const [delPw, setDelPw] = useState('');
  const [delErr, setDelErr] = useState('');
  const [delBusy, setDelBusy] = useState(false);

  /** Poll until the restarted console answers. It is back in about a second; the ceiling exists so
   *  a console that fails to restart surfaces as an error instead of a spinner forever. */
  const waitForRestart = useCallback(async () => {
    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 500));
      try {
        const r = await fetch('/api/selfhost/profile', { cache: 'no-store' });
        if (r.ok) return;
      } catch { /* still down — that is what we are waiting out */ }
    }
    setErr('Your credentials were saved, but the console has not come back. Restart the container.');
  }, []);

  const load = useCallback(async () => {
    try {
      const r = await fetch('/api/selfhost/profile');
      if (!r.ok) throw new Error('unavailable');
      const doc = (await r.json()) as Profile;
      setProfile(doc);
      setUsername(doc.user);
    } catch {
      setErr('Could not load your profile.');
    }
  }, []);

  useEffect(() => { if (SELF_HOSTED) void load(); }, [load]);
  useEffect(() => { setReady(true); }, []);

  const changing = newPassword.length > 0;
  const changingUsername = username.trim() !== (profile?.user || '');
  const mismatch = changing && confirmPassword.length > 0 && newPassword !== confirmPassword;
  const tooShort = changing && newPassword.length < 8;
  // Either field changing is a save, and neither alone is sufficient — the gateway requires the
  // current password for both, so it is required for the button to be live.
  const nothingToChange = !changingUsername && !changing;
  const canSave = !busy && SELF_HOSTED && !!profile && !!currentPassword
    && !nothingToChange && !mismatch && !tooShort
    && (!changing || newPassword === confirmPassword);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(''); setNotice('');
    try {
      const r = await fetch('/api/selfhost/profile', {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          currentPassword,
          username: username.trim(),
          // OMITTED, not sent empty: `undefined` means "keep the current password". Sending '' would
          // ask the gateway to set an empty one. This is the /profile wire body verbatim.
          newPassword: newPassword || undefined,
        }),
      });
      const doc = await r.json().catch(() => null);
      if (!r.ok) { setErr(doc?.detail || 'Could not save your changes.'); return; }
      setCurrentPassword(''); setNewPassword(''); setConfirmPassword('');
      // The console restarts to pick up the new credentials — the sign-in gate reads them only at
      // start-up. Say so, then wait for it rather than firing a request into a closed port and
      // reporting a failure for something that worked.
      setNotice('Saved. Signing every other browser out\u2026');
      await waitForRestart();
      setNotice(changingUsername || changing
        ? 'Saved. Every other signed-in browser has been signed out.'
        : 'Saved.');
      await load();
    } catch {
      setErr('Could not reach this instance.');
    } finally {
      setBusy(false);
    }
  }

  async function onDelete() {
    setDelErr('');
    setDelBusy(true);
    try {
      // The second argument is the confirmation the gateway expects when the account has no
      // password to check (a Google-only account). Preserved verbatim: it is the route's contract,
      // not a detail.
      await deleteAccount(delPw, delPw ? '' : 'DELETE');
      logout();
      router.replace('/login');
    } catch (err) {
      setDelErr(err instanceof Error ? err.message : 'Could not delete account.');
      setDelBusy(false);
    }
  }

  if (!SELF_HOSTED) {
    return (
      <section className="view is-active" id="view-myaccount-security">
        <div className="page">
          <div className="session-empty">This page is not available on this instance.</div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-myaccount-security">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>Security</h1>
            <p>The password you sign in to this instance with, and the option to delete your account.</p>
          </div>
        </div>

        {err ? (
          <div className="notice" role="alert">
            <iconify-icon icon="tabler:alert-triangle" />
            <div><strong>Something went wrong</strong>{err}</div>
          </div>
        ) : null}
        {notice ? (
          <div className="itg-saved" role="status">
            <iconify-icon icon="tabler:check" />{notice}
          </div>
        ) : null}

        {ready ? (
          <>
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">Change password</h2>
                  <p className="hr-meta">{email}</p>
                </div>
              </div>
              <form className="field-stack" onSubmit={save} style={{ maxWidth: '32rem' }}>
                <div className="field">
                  <label htmlFor="sec-user">Username</label>
                  <input id="sec-user" value={username} autoComplete="username"
                    onChange={(e) => setUsername(e.target.value)} />
                  <p className="field-help">
                    What you sign in as. Changing it signs out every other browser.
                  </p>
                </div>

                <div className="field">
                  <label htmlFor="sec-new">New password</label>
                  <input id="sec-new" type="password" value={newPassword}
                    autoComplete="new-password"
                    onChange={(e) => setNewPassword(e.target.value)} />
                  {tooShort ? <p className="field-help">At least 8 characters.</p> : null}
                </div>

                <div className="field">
                  <label htmlFor="sec-confirm">Confirm new password</label>
                  <input id="sec-confirm" type="password" value={confirmPassword}
                    autoComplete="new-password"
                    onChange={(e) => setConfirmPassword(e.target.value)} />
                  {mismatch ? <p className="field-help">Both passwords must match.</p> : null}
                </div>

                <div className="field">
                  <label htmlFor="sec-current">Current password</label>
                  <input id="sec-current" type="password" value={currentPassword}
                    autoComplete="current-password"
                    onChange={(e) => setCurrentPassword(e.target.value)} />
                  <p className="field-help">
                    Required to change it, so an unattended tab can&rsquo;t be used to take over this
                    instance.
                  </p>
                </div>

                <button className="button primary" type="submit" disabled={!canSave}>
                  {busy ? 'Saving\u2026' : 'Change password'}
                </button>
              </form>
              <p className="hr-meta">
                Signed up with Google and have no password yet? Use the reset link on the sign-in
                page to set one.
              </p>
            </section>

            {/* Delete is a separate section rather than a button at the bottom of the password form.
                It is irreversible, it ends the session, and it must not be one more control in a
                list of things you can do here. */}
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">Delete account</h2>
                  <p className="hr-meta">
                    Deleting your account signs you out everywhere immediately. Your data is kept
                    for 30 days, then permanently removed. To restore within 30 days, email
                    contact@harnessrouter.ai from this address.
                  </p>
                </div>
              </div>
              {delOpen ? (
                <div className="field-stack" style={{ maxWidth: '32rem' }}>
                  <div className="field">
                    <label htmlFor="sec-delPw">Confirm with your password</label>
                    <input id="sec-delPw" type="password" value={delPw}
                      autoComplete="current-password"
                      onChange={(e) => setDelPw(e.target.value)} />
                    <p className="field-help">
                      Google-only accounts have no password: leave this blank.
                    </p>
                  </div>
                  {delErr ? (
                    <div className="notice" role="alert">
                      <iconify-icon icon="tabler:alert-triangle" />
                      <div>{delErr}</div>
                    </div>
                  ) : null}
                  <div className="field-stack" style={{ flexDirection: 'row', gap: 8 }}>
                    <button className="button" type="button"
                      onClick={() => setDelOpen(false)} disabled={delBusy}>Cancel</button>
                    <button className="button primary" type="button"
                      onClick={onDelete} disabled={delBusy}>
                      {delBusy ? 'Deleting\u2026' : 'Delete account'}
                    </button>
                  </div>
                </div>
              ) : (
                <button className="button" type="button" onClick={() => setDelOpen(true)}>
                  Delete my account
                </button>
              )}
            </section>
          </>
        ) : null}

        <div className="field-stack">
          <a className="button" href="/myaccount/overview">Back to my account</a>
        </div>
      </div>
    </section>
  );
}