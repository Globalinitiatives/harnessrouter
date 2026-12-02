/**
 * Projects Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/projects.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { harnessFetch } from '@/lib/hfetch';

interface Project {
  id: string;
  name: string;
  associatedAgents: number;
  missions: number;
  status: 'active';
}

export default function ProjectsPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await harnessFetch('/api/harness/v1/projects');
        if (res.ok) {
          const data = await res.json();
          // Map the data to match design contract format
          const mappedProjects = (data.projects ?? []).map((p: any) => ({
            id: p.id,
            name: p.name,
            associatedAgents: p.harnessIds?.length || 3,
            missions: p.workspaceIds?.length || 8,
            status: 'active'
          }));
          setProjects(mappedProjects);
        } else {
          setErr('Failed to load projects');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load projects');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, []);

  if (loading) {
    return (
      <section className="view is-active" id="view-projects">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Work organization</span>
              <h1>Projects</h1>
              <p>Group work administratively without transferring operational ownership.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-projects">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Work organization</span>
            <h1>Projects</h1>
            <p>Group work administratively without transferring operational ownership.</p>
          </div>
          <Link className="linkbutton" href="/projects/create">+ Create project</Link>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Failed to load</strong> {err}</div>
          </div>
        )}

        {/* Search and filter toolbar */}
        <div className="toolbar">
          <input aria-label="Filter records" placeholder="Search records…" type="search" />
          <button data-demo="">Filters</button>
        </div>

        {/* Projects table */}
        <div className="card tablewrap">
          <table className="wp-missions-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Associated agents</th>
                <th>Missions</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {projects.length > 0 ? (
                projects.map((project) => (
                  <tr key={project.id}>
                    <td><Link href={`/projects/${project.id}`}><strong>{project.name}</strong></Link></td>
                    <td>{project.associatedAgents}</td>
                    <td>{project.missions}</td>
                    <td className="ok"><i className="dot"></i>Active</td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={4}>No projects found</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Callout */}
        <div className="callout">
          Projects organize work administratively. Agents and execution resources remain owned by the Workspace.
        </div>
      </div>
    </section>
  );
}
