import React from 'react';
import { Persona } from '../../types/cai-workspace';
import { MorphIcon } from '../common/MorphIcon';
import { Shield, History } from 'lucide';
import { MockDataNotice } from '../common/MockDataBadge';

interface SettingsViewProps {
  currentPersona: Persona;
}

export const SettingsView: React.FC<SettingsViewProps> = ({ currentPersona }) => {
  return (
    <div className="space-y-6 max-w-3xl">
      {/* Header */}
      <div className="page-head">
        <div>
          <h1 className="text-xl font-bold tracking-tight">Settings & Access Governance</h1>
          <p className="text-sm text-[var(--muted-foreground)] mt-1">
            Enterprise RBAC policies, human-in-the-loop triggers, and immutable audit logs.
          </p>
        </div>
      </div>

      <div className="space-y-6">
        {/* Access Control */}
        <div className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] space-y-4">
          <div className="flex items-center gap-2">
            <MorphIcon icon={Shield} size={16} className="text-[var(--blue)]" />
            <h2 className="text-sm font-semibold">Role-Based Access Control (RBAC)</h2>
          </div>
          <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
            Request đang được gửi với danh tính tạm <strong>{currentPersona.full}</strong> — header{' '}
            <span className="mono">X-Dev-User: {currentPersona.id}</span>. Quyền thực tế do backend quyết
            định theo configs/policies, không do giao diện.
          </p>

          <MockDataNotice>
            Ba dòng quyền bên dưới là <strong>dữ liệu mô phỏng</strong>: chưa có route đọc policy/grant
            cho giao diện.
          </MockDataNotice>

          <div className="divide-y divide-[var(--border)] text-xs">
            <div className="py-2.5 flex items-center justify-between">
              <div>
                <span className="font-medium text-[var(--foreground)] block">Task Creation & Assignment</span>
                <span className="text-[var(--muted-foreground)]">Permission to dispatch objectives to team coordinator.</span>
              </div>
              <span className="badge green">Granted</span>
            </div>
            <div className="py-2.5 flex items-center justify-between">
              <div>
                <span className="font-medium text-[var(--foreground)] block">Executive Authorization Required</span>
                <span className="text-[var(--muted-foreground)]">Halt execution on document publication and external writes.</span>
              </div>
              <span className="badge amber">Strict Enforce</span>
            </div>
            <div className="py-2.5 flex items-center justify-between">
              <div>
                <span className="font-medium text-[var(--foreground)] block">Agent Topology Modification</span>
                <span className="text-[var(--muted-foreground)]">Only Workspace Owner can add, remove, or modify agent boundaries.</span>
              </div>
              <span className="badge">{currentPersona.role === 'Owner' ? 'Permitted' : 'Read Only'}</span>
            </div>
          </div>
        </div>

        {/* Audit & Compliance */}
        <div className="p-4 rounded-xl border border-[var(--border)] bg-[var(--background)] space-y-4">
          <div className="flex items-center gap-2">
            <MorphIcon icon={History} size={16} className="text-[var(--purple)]" />
            <h2 className="text-sm font-semibold">Compliance & Audit Logging</h2>
          </div>
          <MockDataNotice>
            Khối audit bên dưới là <strong>dữ liệu mô phỏng</strong>: chưa có route đọc audit log.
          </MockDataNotice>
          <p className="text-xs text-[var(--muted-foreground)] leading-relaxed">
            All agent execution traces, prompt templates, and tool calls are recorded in append-only storage for compliance verification.
          </p>
          <div className="bg-[var(--sidebar)] p-3 rounded-lg border border-[var(--border)] text-xs font-mono text-[var(--muted-foreground)]">
            <div>AUDIT_ID: 8F2A-91C0-CAI-2026</div>
            <div>STATUS: Active · Checkpoint Hash Verified</div>
          </div>
        </div>
      </div>
    </div>
  );
};
