import { UploadWizard } from './UploadWizard'
import { useI18n } from '../lib/i18n'

export function UploadPage() {
  const { t } = useI18n()
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">{t('up.title')}</h1>
      <UploadWizard />
    </div>
  )
}
