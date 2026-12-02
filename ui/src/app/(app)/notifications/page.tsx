/**
 * Notifications Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/notifications.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { harnessFetch } from '@/lib/hfetch';

interface Notification {
  id: string;
  title: string;
  message: string;
  status: 'unread' | 'read';
  time: string;
}

export default function NotificationsPage() {
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [preferences, setPreferences] = useState({
    missionMilestones: true,
    approvalRequests: true,
    resourceDegradation: true
  });

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await harnessFetch('/api/harness/v1/notifications');
        if (res.ok) {
          const data = await res.json();
          // Map the data to match design contract format
          const mappedNotifications = (data.notifications ?? []).map((n: any) => ({
            id: n.id || n.type || 'unknown',
            title: n.title || n.type || 'Notification',
            message: n.message || n.summary || 'No details',
            status: n.read ? 'read' : 'unread',
            time: n.timestamp ? new Date(n.timestamp).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : '—'
          }));
          setNotifications(mappedNotifications);
        } else {
          // Use mock data since backend may not exist yet
          setNotifications([
            { id: '1', title: 'Approval required', message: 'Knowledge ingestion · 8 minutes ago', status: 'unread', time: '19:52' },
            { id: '2', title: 'Mission resumed', message: 'Browser Gateway · 14 minutes ago', status: 'read', time: '19:46' },
            { id: '3', title: 'Evidence available', message: 'Studio interface · 18 minutes ago', status: 'unread', time: '19:42' }
          ]);
        }
      } catch (e: any) {
        // Use mock data since backend may not exist yet
        setNotifications([
          { id: '1', title: 'Approval required', message: 'Knowledge ingestion · 8 minutes ago', status: 'unread', time: '19:52' },
          { id: '2', title: 'Mission resumed', message: 'Browser Gateway · 14 minutes ago', status: 'read', time: '19:46' },
          { id: '3', title: 'Evidence available', message: 'Studio interface · 18 minutes ago', status: 'unread', time: '19:42' }
        ]);
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, []);

  const handlePreferenceChange = (key: string) => {
    setPreferences(prev => ({ ...prev, [key]: !prev[key as keyof typeof prev] }));
  };

  if (loading) {
    return (
      <section className="view is-active" id="view-notifications">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">User notifications</span>
              <h1>Notifications</h1>
              <p>Review user-scoped notifications and deep links.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-notifications">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">User notifications</span>
            <h1>Notifications</h1>
            <p>Review user-scoped notifications and deep links.</p>
          </div>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Failed to load</strong> {err}</div>
          </div>
        )}

        {/* Notifications and delivery preferences split */}
        <div className="wp-overview-bottom">
          {/* Notifications section */}
          <div className="card">
            <div className="cardhead">
              <h2>Notifications</h2>
            </div>
            <div className="panelbody">
              {notifications.length > 0 ? (
                notifications.map((notification) => (
                  <div key={notification.id} className="item">
                    <div>
                      <strong>
                        <Link href={notification.status === 'unread' ? '/approvals' : '/missions'}>
                          {notification.title}
                        </Link>
                      </strong>
                      <p>{notification.message}</p>
                    </div>
                    <span className={`pill ${notification.status === 'unread' ? 'warn' : ''}`}>
                      {notification.status === 'unread' ? 'Unread' : 'Read'}
                    </span>
                  </div>
                ))
              ) : (
                <p style={{ color: '#64748b' }}>No notifications</p>
              )}
            </div>
          </div>

          {/* Delivery preferences section */}
          <div className="card">
            <div className="cardhead">
              <h2>Delivery preferences</h2>
            </div>
            <div className="panelbody">
              <label className="check">
                <input 
                  type="checkbox" 
                  checked={preferences.missionMilestones} 
                  onChange={() => handlePreferenceChange('missionMilestones')}
                />
                Mission milestones
              </label>
              <label className="check">
                <input 
                  type="checkbox" 
                  checked={preferences.approvalRequests} 
                  onChange={() => handlePreferenceChange('approvalRequests')}
                />
                Approval requests
              </label>
              <label className="check">
                <input 
                  type="checkbox" 
                  checked={preferences.resourceDegradation} 
                  onChange={() => handlePreferenceChange('resourceDegradation')}
                />
                Resource degradation
              </label>
              <button className="button primary">Save preferences</button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
