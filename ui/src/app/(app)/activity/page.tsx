/**
 * Activity Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/activity.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { harnessFetch } from '@/lib/hfetch';

interface ActivityEvent {
  id: string;
  title: string;
  summary: string;
  time: string;
}

export default function ActivityPage() {
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await harnessFetch('/api/harness/v1/activity?limit=20');
        if (res.ok) {
          const data = await res.json();
          // Map the data to match design contract format
          const mappedEvents = (data.activity ?? []).map((e: any) => ({
            id: e.id || e.kind || 'unknown',
            title: e.summary || e.kind || 'Unknown',
            summary: e.summary || 'No details',
            time: e.at ? new Date(e.at).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : '—'
          }));
          setEvents(mappedEvents);
        } else {
          setErr('Failed to load activity');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load activity');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, []);

  if (loading) {
    return (
      <section className="view is-active" id="view-activity">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Work history</span>
              <h1>Activity</h1>
              <p>Inspect chronological operational events.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-activity">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Work history</span>
            <h1>Activity</h1>
            <p>Inspect chronological operational events.</p>
          </div>
          <Link className="linkbutton" href="/approvals">Attention inbox</Link>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Failed to load</strong> {err}</div>
          </div>
        )}

        {/* Workspace activity section */}
        <section className="card">
          <div className="cardhead">
            <h2>Workspace activity</h2>
          </div>
          <div className="panelbody">
            <div className="timeline">
              {events.length > 0 ? (
                events.map((event) => (
                  <div key={event.id} className="event">
                    <time>{event.time}</time>
                    <strong>{event.title}</strong>
                    <p>{event.summary}</p>
                  </div>
                ))
              ) : (
                <p style={{ color: '#64748b' }}>No activity yet</p>
              )}
            </div>
          </div>
        </section>
      </div>
    </section>
  );
}
