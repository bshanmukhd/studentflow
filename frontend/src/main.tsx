import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { CheckPage } from './pages/CheckPage'
import './index.css'
import { I18nProvider } from './lib/i18n'
import { AppStateProvider } from './lib/state'

const qc = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1, staleTime: 30_000 } } })

// /check is the student page: its own tree, no tutor navigation or tutor state
const student = window.location.pathname.startsWith('/check')

createRoot(document.getElementById('root')!).render(
  student ? (
    <StrictMode>
      <QueryClientProvider client={qc}>
        <I18nProvider>
          <CheckPage />
        </I18nProvider>
      </QueryClientProvider>
    </StrictMode>
  ) : (
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <I18nProvider>
          <AppStateProvider>
            <App />
          </AppStateProvider>
        </I18nProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>
  ),
)
