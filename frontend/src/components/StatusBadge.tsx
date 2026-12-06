import { useI18n } from '../lib/i18n'
import { Badge } from './ui'

export function StatusBadge({ complete, instructor }: { complete: boolean; instructor?: boolean }) {
  const { t } = useI18n()
  return (
    <span className="inline-flex gap-1">
      {complete ? <Badge tone="ok">{t('status.complete')}</Badge> : <Badge tone="warn">{t('status.incomplete')}</Badge>}
      {instructor && <Badge tone="info">{t('status.instructor')}</Badge>}
    </span>
  )
}
