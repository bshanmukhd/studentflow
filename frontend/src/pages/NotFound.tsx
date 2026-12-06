import { MapPinOff } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Card, EmptyState } from '../components/ui'
import { useI18n } from '../lib/i18n'

export function NotFound() {
  const { t } = useI18n()
  return (
    <Card>
      <EmptyState icon={<MapPinOff size={36} aria-hidden />} title={t('g.notFoundTitle')} body={t('g.notFoundBody')}>
        <Link to="/" className="inline-flex h-9 items-center rounded-lg bg-accent px-3 font-medium text-accent-fg hover:opacity-90">{t('g.toOverview')}</Link>
      </EmptyState>
    </Card>
  )
}
