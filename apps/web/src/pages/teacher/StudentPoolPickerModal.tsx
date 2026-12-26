import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Search,
  Square,
  Users,
  X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { StudentPoolItem } from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';

export interface StudentPoolPickerModalProps {
  open: boolean;
  title: string;
  excludeClassId?: string;
  excludeBootcampId?: string;
  onClose: () => void;
  onConfirm: (studentIds: string[]) => Promise<void>;
}

const PAGE_SIZE = 20;

const PHASE_OPTIONS = [
  { value: '', label: '全部阶段' },
  { value: '0', label: 'Phase 0 · 启蒙' },
  { value: '1', label: 'Phase 1 · 语法入门' },
  { value: '2', label: 'Phase 2 · CSP-J 普及' },
  { value: '3', label: 'Phase 3 · CSP-S 提高' },
  { value: '4', label: 'Phase 4 · NOIP 冲刺' },
  { value: '5', label: 'Phase 5 · 省选高阶' },
];

function formatDateShort(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export const StudentPoolPickerModal: React.FC<StudentPoolPickerModalProps> = ({
  open,
  title,
  excludeClassId,
  excludeBootcampId,
  onClose,
  onConfirm,
}) => {
  const [query, setQuery] = useState('');
  const [phase, setPhase] = useState<string>('');
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<StudentPoolItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setSelectedIds(new Set());
    setQuery('');
    setPhase('');
    setUnassignedOnly(false);
    setPage(1);
    setLoadError(null);
    setSubmitError(null);
  }, [open, excludeClassId, excludeBootcampId]);

  useEffect(() => {
    setPage(1);
  }, [query, phase, unassignedOnly]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      setLoadError(null);
      api
        .getTeacherStudentPool({
          q: query.trim() || undefined,
          phase: phase !== '' ? Number(phase) : undefined,
          unassigned_only: unassignedOnly || undefined,
          exclude_class_id: excludeClassId || undefined,
          exclude_bootcamp_id: excludeBootcampId || undefined,
          page,
          page_size: PAGE_SIZE,
        })
        .then((res) => {
          if (!active) return;
          setItems(res.items || []);
          setTotal(res.total || 0);
        })
        .catch((err) => {
          if (!active) return;
          setItems([]);
          setTotal(0);
          setLoadError(err instanceof ApiError ? err.message : '加载学生池失败');
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 160);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, query, phase, unassignedOnly, excludeClassId, excludeBootcampId, page]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, submitting, onClose]);

  const pageIds = useMemo(() => items.map((s) => s.id), [items]);
  const allPageSelected = useMemo(
    () => pageIds.length > 0 && pageIds.every((id) => selectedIds.has(id)),
    [pageIds, selectedIds]
  );

  const toggleOne = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const toggleSelectAllPage = useCallback(() => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allPageSelected) {
        pageIds.forEach((id) => next.delete(id));
      } else {
        pageIds.forEach((id) => next.add(id));
      }
      return next;
    });
  }, [allPageSelected, pageIds]);

  const handleConfirm = async () => {
    if (selectedIds.size === 0 || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await onConfirm(Array.from(selectedIds));
      onClose();
    } catch (err) {
      setSubmitError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : '操作失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (!open) return null;

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-950/45 backdrop-blur-[1px] flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className="w-full max-w-4xl max-h-[86vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 shadow-elevated flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <Users className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
            <h2 className="text-sm font-bold text-slate-900 dark:text-white truncate">{title}</h2>
            <span className="text-xs text-slate-400 tabular-nums shrink-0">
              共 {total} 名可选
            </span>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
            aria-label="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Filter Bar */}
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-900/60 flex flex-wrap items-center justify-between gap-2.5 shrink-0">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索姓名或账号"
                className="h-9 w-56 pl-8 pr-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-800 dark:text-slate-100 focus:outline-none focus:border-blue-500"
              />
            </div>

            <select
              aria-label="按阶段筛选"
              value={phase}
              onChange={(e) => setPhase(e.target.value)}
              className="h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
            >
              {PHASE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <label className="h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 inline-flex items-center gap-2 text-xs text-slate-700 dark:text-slate-200 cursor-pointer select-none hover:border-blue-400 transition-colors">
              <input
                type="checkbox"
                checked={unassignedOnly}
                onChange={(e) => setUnassignedOnly(e.target.checked)}
                className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              />
              <span>仅未分班</span>
            </label>
          </div>

          {selectedIds.size > 0 && (
            <button
              type="button"
              onClick={() => setSelectedIds(new Set())}
              className="text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
            >
              清空已选 ({selectedIds.size})
            </button>
          )}
        </div>

        {/* Inline Errors */}
        {(loadError || submitError) && (
          <div className="px-5 py-2.5 bg-red-50 dark:bg-red-950/40 border-b border-red-200/80 dark:border-red-900 text-xs text-red-700 dark:text-red-300 shrink-0">
            {submitError || loadError}
          </div>
        )}

        {/* Table Body */}
        <div className="flex-1 overflow-y-auto min-h-[260px]">
          {loading ? (
            <PageLoader compact />
          ) : items.length === 0 ? (
            <div className="py-16 text-center text-xs text-slate-400">
              暂无符合条件的可选学生
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead className="sticky top-0 z-10 bg-slate-50 dark:bg-slate-900 border-b border-slate-100 dark:border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2.5 pl-5 pr-2 w-10">
                      <button
                        type="button"
                        onClick={toggleSelectAllPage}
                        className="text-slate-500 hover:text-blue-600 flex items-center"
                        aria-label="全选本页"
                        title="全选本页"
                      >
                        {allPageSelected ? (
                          <CheckSquare className="w-4 h-4 text-blue-600" />
                        ) : (
                          <Square className="w-4 h-4" />
                        )}
                      </button>
                    </th>
                    <th className="py-2.5 px-2.5">学生</th>
                    <th className="py-2.5 px-2.5">校区</th>
                    <th className="py-2.5 px-2.5">阶段</th>
                    <th className="py-2.5 px-2.5 text-right w-20">Rating</th>
                    <th className="py-2.5 px-2.5">当前班级</th>
                    <th className="py-2.5 pl-2.5 pr-5 text-right w-28">到期日</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {items.map((stu) => {
                    const checked = selectedIds.has(stu.id);
                    const expiringSoon =
                      stu.days_until_expiry !== null &&
                      stu.days_until_expiry !== undefined &&
                      stu.days_until_expiry <= 30;
                    const expired =
                      stu.days_until_expiry !== null &&
                      stu.days_until_expiry !== undefined &&
                      stu.days_until_expiry < 0;

                    return (
                      <tr
                        key={stu.id}
                        onClick={() => toggleOne(stu.id)}
                        className={`cursor-pointer transition-colors ${
                          checked
                            ? 'bg-blue-50/60 dark:bg-blue-950/30'
                            : 'hover:bg-slate-50/80 dark:hover:bg-slate-800/40'
                        }`}
                      >
                        <td className="py-2.5 pl-5 pr-2">
                          {checked ? (
                            <CheckSquare className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                          ) : (
                            <Square className="w-4 h-4 text-slate-300 dark:text-slate-600" />
                          )}
                        </td>
                        <td className="py-2.5 px-2.5">
                          <div className="font-semibold text-slate-900 dark:text-white">
                            {stu.display_name}
                          </div>
                          <div className="text-[11px] font-mono text-slate-400">
                            @{stu.username}
                          </div>
                        </td>
                        <td className="py-2.5 px-2.5 text-slate-600 dark:text-slate-300">
                          {stu.campus_name || '—'}
                        </td>
                        <td className="py-2.5 px-2.5">
                          <span className="inline-flex px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 font-medium">
                            {stu.stage_label || '—'}
                          </span>
                        </td>
                        <td className="py-2.5 px-2.5 text-right font-mono font-semibold text-slate-800 dark:text-slate-100 tabular-nums">
                          {stu.oi_rating}
                        </td>
                        <td className="py-2.5 px-2.5">
                          {stu.class_names && stu.class_names.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {stu.class_names.slice(0, 2).map((cname) => (
                                <span
                                  key={cname}
                                  className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 text-[11px]"
                                >
                                  {cname}
                                </span>
                              ))}
                              {stu.class_names.length > 2 && (
                                <span className="text-[11px] text-slate-400">
                                  +{stu.class_names.length - 2}
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="text-slate-400">未分班</span>
                          )}
                        </td>
                        <td className="py-2.5 pl-2.5 pr-5 text-right font-mono tabular-nums">
                          <span
                            className={
                              expired
                                ? 'text-red-600 dark:text-red-400 font-semibold'
                                : expiringSoon
                                ? 'text-amber-600 dark:text-amber-400 font-medium'
                                : 'text-slate-500 dark:text-slate-400'
                            }
                          >
                            {formatDateShort(stu.expires_at)}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Footer Pagination + Actions */}
        <div className="px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3 text-xs text-slate-500">
            <span className="font-semibold text-slate-800 dark:text-slate-100 tabular-nums">
              已选 {selectedIds.size} 人
            </span>
            {total > PAGE_SIZE && (
              <div className="flex items-center gap-1.5 pl-2 border-l border-slate-200 dark:border-slate-700">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="h-7 px-2 rounded border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center"
                  aria-label="上一页"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
                <span className="tabular-nums px-1">
                  {page} / {totalPages}
                </span>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  className="h-7 px-2 rounded border border-slate-200 dark:border-slate-700 hover:border-blue-500 disabled:opacity-40 inline-flex items-center"
                  aria-label="下一页"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              取消
            </button>
            <button
              type="button"
              disabled={selectedIds.size === 0 || submitting}
              onClick={handleConfirm}
              className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-45 text-white text-xs font-semibold transition-colors"
            >
              {submitting ? '加入中...' : `确认加入 (${selectedIds.size})`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default StudentPoolPickerModal;
