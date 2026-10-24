import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, Download, FileCog, Plus } from 'lucide';
import {
  downloadTemplateBundle, getCatalogEntry, getLibraryTemplate, type ApiError, type CatalogDetail, type LibraryAddReceipt, type OrgTemplateDetail,
} from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';
import { ApiErrorBanner } from '../../common/ApiStateBanner';
import { InlineAlert } from '../../common/InlineAlert';
import { LoadingRegion, SkeletonList } from '../../common/Loading';
import { Markdown } from '../../common/Markdown';
import { MorphIcon } from '../../common/MorphIcon';
import { toastApiError, toastSuccess } from '../../common/Toaster';
import { LibraryAddDialog } from './LibraryAddDialog';
import { BADGE, CARD, CategoryTile, CountsLine, Section, useLocalized } from './libraryParts';

/**
 * Trang chi tiết của thư viện (Spec 162 §4): một mục danh mục (`/library/catalog/:entry`) hoặc một Template org gốc giữ
 * (`/library/templates/:id`). Liệt kê điều Template mang theo: đội agent, điều agent biết, kỹ năng, việc tự chạy, ứng dụng
 * (kèm số thao tác ghi, luôn qua duyệt), role và slot. Không có người hay giá trị slot.
 */

type Detail = CatalogDetail | OrgTemplateDetail;

const SECTION_IDS = ['team', 'knowledge', 'skills', 'routines', 'apps', 'roles', 'slots'] as const;

/** Dòng tiêu đề đầu của AGENTS.md ("# Quy ước chung") trùng nhãn của khung nên bỏ. */
const withoutTitle = (text: string) => text.replace(/^#{1,6} [^\n]*\n+/, '');

function None() {
  const { t } = useTranslation();
  return <p className="text-sm text-[var(--muted-foreground)]">{t('library.none')}</p>;
}

function Rows({ children }: { children: React.ReactNode }) {
  return <ul className={`${CARD} divide-y divide-[var(--border)]`}>{children}</ul>;
}

function DetailSections({ detail }: { detail: Detail }) {
  const { t } = useTranslation();
  const names = Object.fromEntries(detail.team.map((agent) => [agent.agent_id, agent.name]));
  return (
    <div className="space-y-8">
      <Section id="library-team" title={t('library.sections.team')}>
        {detail.team.length ? (
          <ul className="grid gap-3 md:grid-cols-2">
            {detail.team.map((agent) => (
              <li key={agent.agent_id} className={`${CARD} space-y-2 p-4`}>
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <h3 className="text-sm font-semibold">{agent.name}</h3>
                  {agent.position ? <span className="text-xs text-[var(--muted-foreground)]">{agent.position}</span> : null}
                  {agent.disabled ? <span className={`${BADGE} text-[var(--muted-foreground)]`}>{t('library.agentOff')}</span> : null}
                </div>
                {agent.responsibilities ? <p className="line-clamp-4 whitespace-pre-line text-xs leading-5 text-[var(--muted-foreground)]">{agent.responsibilities}</p> : null}
                {agent.reports_to ? <p className="text-xs">{t('library.reportsTo', { name: names[agent.reports_to] ?? agent.reports_to })}</p> : null}
                {agent.starters?.length ? (
                  <div className="space-y-1">
                    <h4 className="text-xs font-medium text-[var(--muted-foreground)]">{t('library.starters')}</h4>
                    <ul className="list-disc space-y-0.5 ps-4 text-xs leading-5">
                      {agent.starters.map((starter) => <li key={starter}>{starter}</li>)}
                    </ul>
                  </div>
                ) : null}
                {agent.skills.length ? (
                  <div className="flex flex-wrap gap-1">
                    {agent.skills.map((skill) => <span key={skill} className={`${BADGE} mono`}>{skill}</span>)}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        ) : <None />}
      </Section>

      <Section id="library-knowledge" title={t('library.sections.knowledge')}>
        {detail.knowledge.conventions || detail.knowledge.corpora.length ? (
          <div className="space-y-3">
            {detail.knowledge.conventions ? (
              <div className={`${CARD} space-y-1 p-4`}>
                <h3 className="text-xs font-medium text-[var(--muted-foreground)]">{t('library.conventions')}</h3>
                <Markdown className="text-sm">{withoutTitle(detail.knowledge.conventions)}</Markdown>
              </div>
            ) : null}
            {detail.knowledge.corpora.length ? (
              <div className="space-y-1">
                <h3 className="text-xs font-medium text-[var(--muted-foreground)]">{t('library.corpora')}</h3>
                <Rows>
                  {detail.knowledge.corpora.map((corpus) => (
                    <li key={corpus.corpus_id} className="space-y-0.5 px-4 py-2.5">
                      <span className="mono block text-xs font-medium">{corpus.corpus_id}</span>
                      {corpus.description ? <span className="block text-xs text-[var(--muted-foreground)]">{corpus.description}</span> : null}
                      <span className="block text-xs text-[var(--muted-foreground)]">{t('library.corpusSource', { source: corpus.source })}</span>
                    </li>
                  ))}
                </Rows>
              </div>
            ) : null}
          </div>
        ) : <None />}
      </Section>

      <Section id="library-skills" title={t('library.sections.skills')}>
        {detail.skills.length ? (
          <Rows>
            {detail.skills.map((skill) => (
              <li key={skill.skill_id} className="space-y-0.5 px-4 py-2.5">
                <span className="block text-sm font-medium">{skill.name}{skill.name !== skill.skill_id
                  ? <span className="mono ms-2 text-xs font-normal text-[var(--muted-foreground)]">{skill.skill_id}</span> : null}</span>
                {skill.description ? <span className="block text-xs leading-5 text-[var(--muted-foreground)]">{skill.description}</span> : null}
                {skill.required_tools.length ? (
                  <span className="mono block text-xs text-[var(--muted-foreground)] [overflow-wrap:anywhere]">
                    {t('library.requiredTools', { tools: skill.required_tools.join(', ') })}
                  </span>
                ) : null}
              </li>
            ))}
          </Rows>
        ) : <None />}
      </Section>

      <Section id="library-routines" title={t('library.sections.routines')}>
        {detail.routines.length ? (
          <div className="space-y-2">
            {/* TP-4 / Spec 165: routine của Template luôn bắt đầu tắt ở tổ chức nhận. */}
            <p className="text-xs text-[var(--muted-foreground)]">{t('library.routinesStartOff')}</p>
            <Rows>
              {detail.routines.map((routine) => (
                <li key={routine.routine_id} className="space-y-0.5 px-4 py-2.5">
                  <span className="flex flex-wrap items-baseline gap-2 text-sm font-medium">
                    {t('library.routineAt', { time: routine.schedule, timezone: routine.timezone })}
                    <span className={`${BADGE} font-normal text-[var(--muted-foreground)]`}>{t('library.routineOff')}</span>
                  </span>
                  <span className="block text-xs text-[var(--muted-foreground)]">{t('library.routineTarget', { name: routine.target_name })}</span>
                  {routine.task ? <span className="block whitespace-pre-line text-xs leading-5">{routine.task}</span> : null}
                </li>
              ))}
            </Rows>
          </div>
        ) : <None />}
      </Section>

      <Section id="library-apps" title={t('library.sections.apps')}>
        {detail.apps.length ? (
          <Rows>
            {detail.apps.map((app) => (
              <li key={app.app_id} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-2.5">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <span className="block text-sm font-medium">{app.name}</span>
                  <span className="block text-xs text-[var(--muted-foreground)]">
                    {t('library.appTools', { count: app.tools.length })} · {app.writes
                      ? t('library.appWrites', { count: app.writes }) : t('library.appReadOnly')}
                  </span>
                </div>
                {!app.available ? <span className={`${BADGE} border-transparent bg-[var(--amber-soft)] text-[var(--amber)]`}>{t('library.appMissing')}</span> : null}
              </li>
            ))}
          </Rows>
        ) : <None />}
      </Section>

      <Section id="library-roles" title={t('library.sections.roles')}>
        {detail.roles.length ? (
          <Rows>
            {detail.roles.map((role) => (
              <li key={role.role_id} className="space-y-0.5 px-4 py-2.5">
                <span className="block text-sm font-medium">{role.title}<span className="mono ms-2 text-xs font-normal text-[var(--muted-foreground)]">{role.role_id}</span></span>
                {role.responsibilities ? <span className="block text-xs leading-5 text-[var(--muted-foreground)]">{role.responsibilities}</span> : null}
              </li>
            ))}
          </Rows>
        ) : <None />}
      </Section>

      <Section id="library-slots" title={t('library.sections.slots')} hint={detail.slots.length ? t('library.slotsHint') : undefined}>
        {detail.slots.length ? (
          <Rows>
            {detail.slots.map((slot) => (
              <li key={slot.name} className="space-y-0.5 px-4 py-2.5">
                <span className="block text-sm">
                  <span className="mono font-medium">{slot.name}</span>
                  <span className="ms-2 text-xs text-[var(--muted-foreground)]">{slot.type}{slot.required ? ` · ${t('library.slotRequired')}` : ''}</span>
                </span>
                {slot.description ? <span className="block text-xs text-[var(--muted-foreground)]">{slot.description}</span> : null}
              </li>
            ))}
          </Rows>
        ) : <None />}
      </Section>
    </div>
  );
}

/** Mục lục bên phải (màn rộng): nhảy tới từng phần. */
function Contents({ detail }: { detail: Detail }) {
  const { t } = useTranslation();
  const count: Record<(typeof SECTION_IDS)[number], number> = {
    team: detail.team.length, knowledge: detail.knowledge.corpora.length + (detail.knowledge.conventions ? 1 : 0),
    skills: detail.skills.length, routines: detail.routines.length, apps: detail.apps.length, roles: detail.roles.length,
    slots: detail.slots.length,
  };
  return (
    <nav aria-label={t('library.contents')} className="hidden lg:block">
      <div className="sticky top-4 space-y-1">
        <p className="text-xs font-medium text-[var(--muted-foreground)]">{t('library.contents')}</p>
        <ul className="space-y-0.5 text-sm">
          {SECTION_IDS.map((id) => (
            <li key={id}>
              <a href={`#library-${id}`} className="flex items-center justify-between gap-2 rounded-md px-2 py-1 hover:bg-[var(--muted)]"
                onClick={(event) => { event.preventDefault(); document.getElementById(`library-${id}`)?.scrollIntoView?.({ block: 'start' }); }}>
                <span>{t(`library.sections.${id}`)}</span>
                <span className="text-xs text-[var(--muted-foreground)]">{count[id]}</span>
              </a>
            </li>
          ))}
        </ul>
      </div>
    </nav>
  );
}

function DetailFrame({ loading, error, onRetry, children }: {
  loading: boolean; error: ApiError | null; onRetry: () => void; children: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section className="mx-auto w-full max-w-6xl space-y-5">
      <Link to="/library" className="btn ghost small -ms-2 inline-flex">
        <MorphIcon icon={ArrowLeft} size={14} />{t('library.back')}
      </Link>
      {error ? (
        error.status === 404 ? <p role="status" className={`${CARD} p-4 text-sm`}>{t('library.notFound')}</p>
          : error.code === 'library_root_only' ? <p role="status" className={`${CARD} p-4 text-sm`}>{t('library.rootOnly')}</p>
            : <ApiErrorBanner error={error} onRetry={onRetry} />
      ) : (
        <LoadingRegion loading={loading} skeleton={<SkeletonList rows={4} lines={2} />}>{children}</LoadingRegion>
      )}
    </section>
  );
}

function Body({ detail, header }: { detail: Detail; header: React.ReactNode }) {
  return (
    <div className="space-y-6">
      {header}
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_12rem]">
        <DetailSections detail={detail} />
        <Contents detail={detail} />
      </div>
    </div>
  );
}

export function LibraryCatalogDetail({ devUser, entryId }: { devUser: string; entryId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const text = useLocalized();
  const resource = useApiResource((signal) => getCatalogEntry(entryId, { devUser, signal }), [devUser, entryId]);
  const [adding, setAdding] = useState<{ asTemplateId?: string } | null>(null);
  const detail = resource.data;

  const added = (receipt: LibraryAddReceipt) => {
    setAdding(null);
    navigate(`/library/templates/${encodeURIComponent(receipt.template_id)}`);
  };
  const openCopy = (id: string) => navigate(`/library/templates/${encodeURIComponent(id)}`);
  const copy = detail?.in_org;
  const ownCopyId = copy && copy.template_id !== detail?.template_id ? copy.template_id : undefined;

  return (
    <DetailFrame loading={resource.loading} error={resource.error} onRetry={resource.reload}>
      {detail ? (
        <Body detail={detail} header={(
          <header className="space-y-4">
            <div className="flex flex-wrap items-start gap-4">
              <CategoryTile category={detail.category} large />
              <div className="min-w-0 flex-1 space-y-1">
                <h1 className="text-xl font-semibold leading-tight">{text(detail.title)}</h1>
                <p className="text-xs text-[var(--muted-foreground)]">
                  {t(`library.categories.${detail.category}`)} · {t('library.publisher', { publisher: detail.publisher })}
                  <span className="mono"> · {detail.template_id}</span>
                </p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {detail.sample ? <span className={BADGE}>{t('library.sample')}</span> : null}
                  {detail.signup ? <span className={BADGE}>{t('library.signup')}</span> : null}
                  {copy ? (copy.current
                    ? <span className={`${BADGE} border-transparent bg-[var(--green-soft)] text-[var(--green)]`}>{t('library.added', { version: copy.version })}</span>
                    : <span className={`${BADGE} border-transparent bg-[var(--info-soft)] text-[var(--info)]`}>{t('library.updateAvailable')}</span>) : null}
                </div>
              </div>
              <div className="flex w-full flex-wrap gap-2 sm:w-auto">
                {!copy ? (
                  <button type="button" className="btn primary" onClick={() => setAdding({})}>
                    <MorphIcon icon={Plus} size={14} />{t('library.add')}
                  </button>
                ) : copy.current ? (
                  <>
                    <button type="button" className="btn primary" onClick={() => openCopy(copy.template_id)}>{t('library.openAdded')}</button>
                    <button type="button" className="btn" onClick={() => setAdding({})}>{t('library.addAgain')}</button>
                  </>
                ) : (
                  <>
                    <button type="button" className="btn primary" onClick={() => setAdding({ asTemplateId: ownCopyId })}>{t('library.update')}</button>
                    <button type="button" className="btn" onClick={() => openCopy(copy.template_id)}>{t('library.openAdded')}</button>
                  </>
                )}
              </div>
            </div>
            <p className="max-w-3xl text-sm leading-6">{text(detail.summary)}</p>
            <CountsLine counts={detail.counts} className="block" />
            {detail.sample ? <InlineAlert severity="info">{t('library.sampleHint')}</InlineAlert> : null}
          </header>
        )} />
      ) : null}
      {adding && detail ? (
        <LibraryAddDialog devUser={devUser} entryId={entryId} title={text(detail.title)} asTemplateId={adding.asTemplateId}
          onClose={() => setAdding(null)} onAdded={added} />
      ) : null}
    </DetailFrame>
  );
}

export function LibraryTemplateDetail({ devUser, templateId }: { devUser: string; templateId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const resource = useApiResource((signal) => getLibraryTemplate(templateId, { devUser, signal }), [devUser, templateId]);
  const [exporting, setExporting] = useState(false);
  const detail = resource.data;
  const origin = detail?.origin.startsWith('catalog:') ? 'catalog' : detail?.origin === 'import' ? 'import' : 'org';

  const exportBundle = async () => {
    if (!detail) return;
    setExporting(true);
    try {
      const file = await downloadTemplateBundle({ devUser, template_id: detail.in_use ? undefined : detail.template_id });
      toastSuccess(t('library.exported', { file }));
    } catch (cause) {
      toastApiError(cause);
    } finally {
      setExporting(false);
    }
  };

  return (
    <DetailFrame loading={resource.loading} error={resource.error} onRetry={resource.reload}>
      {detail ? (
        <Body detail={detail} header={(
          <header className="space-y-4">
            <div className="flex flex-wrap items-start gap-4">
              <span aria-hidden="true" className="grid h-12 w-12 flex-none place-items-center rounded-lg bg-[var(--muted)]">
                <MorphIcon icon={FileCog} size={24} />
              </span>
              <div className="min-w-0 flex-1 space-y-1">
                <h1 className="text-xl font-semibold leading-tight [overflow-wrap:anywhere]">{detail.name}</h1>
                <p className="mono text-xs text-[var(--muted-foreground)]">{detail.template_id} · {t('library.version', { version: detail.version })}</p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {detail.in_use ? <span className={`${BADGE} border-transparent bg-[var(--green-soft)] text-[var(--green)]`}>{t('library.inUse')}</span> : null}
                  {detail.spaces ? <span className={BADGE}>{t('library.spaces', { count: detail.spaces })}</span> : null}
                  <span className={`${BADGE} text-[var(--muted-foreground)]`}>{t(`library.origin.${origin}`)}</span>
                </div>
              </div>
              <div className="flex w-full flex-wrap gap-2 sm:w-auto">
                <button type="button" className="btn primary"
                  onClick={() => navigate('/template', { state: { templateId: detail.in_use ? null : detail.template_id, nonce: Date.now() } })}>
                  {t('library.openInTemplate')}
                </button>
                <button type="button" className="btn"
                  onClick={() => navigate('/admin', { state: { adminTab: 'spaces', openSpace: { template_id: detail.template_id, version: detail.version }, nonce: Date.now() } })}>
                  {t('library.openSpace')}
                </button>
                <button type="button" className="btn" disabled={exporting} onClick={() => void exportBundle()}>
                  <MorphIcon icon={Download} size={14} />{exporting ? t('library.exporting') : t('library.export')}
                </button>
              </div>
            </div>
            {detail.description ? <p className="max-w-3xl whitespace-pre-line text-sm leading-6">{detail.description}</p> : null}
            <CountsLine counts={detail.counts} className="block" />
          </header>
        )} />
      ) : null}
    </DetailFrame>
  );
}
