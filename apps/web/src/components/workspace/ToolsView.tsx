import React from 'react';
import { SourceItem } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Database, FileText, Globe, CheckCircle2, Lock } from 'lucide';
import { MockDataNotice } from '../common/MockDataBadge';

interface ToolsViewProps {
  sources: Record<string, SourceItem>;
}

export const ToolsView: React.FC<ToolsViewProps> = ({ sources }) => {
  const toolsList = [
    {
      name: 'SharePoint Online (Enterprise RAG)',
      type: 'Knowledge Ingestion & Vector Index',
      status: 'Connected',
      desc: 'Real connector indexing synthetic corporate documents with permission-aware semantic retrieval.',
      icon: <MorphIcon icon={Database} size={20} className="text-teal-600" />,
    },
    {
      name: 'Atlassian Confluence',
      type: 'Documentation Sync',
      status: 'Connected',
      desc: 'Enables agents to retrieve team standards and draft pages for executive review before publishing.',
      icon: <MorphIcon icon={FileText} size={20} className="text-[var(--blue)]" />,
    },
    {
      name: 'Google Drive Enterprise',
      type: 'File & Research Ingestion',
      status: 'Connected',
      desc: 'Secure read-only connector parsing shared vendor dossiers, spreadsheets and onboarding feedback.',
      icon: <MorphIcon icon={FileText} size={20} className="text-[var(--amber)]" />,
    },
    {
      name: 'Curated Web Search',
      type: 'External Research',
      status: 'Active',
      desc: 'Scoped web retrieval providing groundable citations for competitive analysis and benchmarking.',
      icon: <MorphIcon icon={Globe} size={20} className="text-[var(--purple)]" />,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="page-head">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Tools & Knowledge Sources</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Enterprise integrations and document repositories authorized for agent retrieval and execution.
          </p>
        </div>
      </div>

      <MockDataNotice>
        Danh mục công cụ và nguồn tri thức là <strong>dữ liệu mô phỏng</strong>: contract chưa có route
        nào cho connector hay corpus. Trạng thái "Connected" bên dưới không phản ánh kết nối thật.
      </MockDataNotice>

      {/* Integration Connectors */}
      <div>
        <h2 className="text-sm font-semibold mb-3 text-[var(--foreground)]">Configured Integrations</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {toolsList.map((item, i) => (
            <div
              key={i}
              className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] space-y-3"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 rounded-lg bg-[var(--secondary)] flex items-center justify-center">
                    {item.icon}
                  </div>
                  <div>
                    <h3 className="text-xs font-semibold">{item.name}</h3>
                    <p className="text-[11px] text-[var(--muted-foreground)]">{item.type}</p>
                  </div>
                </div>
                <span className="badge green flex items-center gap-1">
                  <MorphIcon icon={CheckCircle2} size={12} />
                  <span>{item.status}</span>
                </span>
              </div>
              <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
                {item.desc}
              </p>
            </div>
          ))}
        </div>
      </div>

      {/* Active Knowledge Sources */}
      <div>
        <h2 className="text-sm font-semibold mb-3 text-[var(--foreground)]">Active Grounded Sources</h2>
        <div className="border border-[var(--border)] rounded-xl overflow-hidden bg-[var(--background)]">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-[var(--sidebar)] border-b border-[var(--border)] text-left">
                <th className="p-3 pl-4">Source Title</th>
                <th className="p-3">Connector</th>
                <th className="p-3">Location</th>
                <th className="p-3 pr-4">Access Classification</th>
              </tr>
            </thead>
            <tbody>
              {Object.values(sources).map((src) => (
                <tr key={src.id} className="border-b border-[var(--border)] hover:bg-[var(--secondary)]/40">
                  <td className="p-3 pl-4 font-medium text-[var(--foreground)]">{src.name}</td>
                  <td className="p-3"><span className="badge blue">{src.system}</span></td>
                  <td className="p-3 text-[var(--muted-foreground)] font-mono">{src.location}</td>
                  <td className="p-3 pr-4">
                    {src.private ? (
                      <span className="badge amber flex items-center gap-1 w-fit">
                        <MorphIcon icon={Lock} size={12} /> Internal Confidential
                      </span>
                    ) : (
                      <span className="badge">Team Shared</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
