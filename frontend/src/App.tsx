import { Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Loading } from './components/ui'
import { useApp } from './lib/state'
import { DataPage, NoData } from './pages/DataPage'
import { NotFound } from './pages/NotFound'
import { UploadPage } from './pages/UploadPage'
import { RawTablesPage } from './pages/RawTablesPage'
import { ProcessMapPage } from './pages/ProcessMapPage'
import { VariantsPage } from './pages/VariantsPage'
import { OverviewPage } from './pages/OverviewPage'
import { ConformancePage } from './pages/ConformancePage'
import { KpiPage } from './pages/KpiPage'
import { StudentsPage } from './pages/StudentsPage'
import { CohortPage } from './pages/CohortPage'
import { RootCausePage } from './pages/RootCausePage'
import { RulesPage } from './pages/RulesPage'
import { KbPage } from './pages/KbPage'
import { LivePage } from './pages/LivePage'
import { CoursePage } from './pages/CoursePage'
import { CourseGroupPage } from './pages/CourseGroupPage'
import { CourseStudentPage } from './pages/CourseStudentPage'
import { CourseSetupPage } from './pages/CourseSetupPage'
import type { ReactNode } from 'react'

/** Analysis pages need a dataset; without one they show the empty state. */
function NeedsData({ children }: { children: ReactNode }) {
  const { dataset, datasetsLoading } = useApp()
  if (datasetsLoading) return <Loading />
  if (!dataset) return <NoData />
  return <>{children}</>
}

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<NeedsData><OverviewPage /></NeedsData>} />
        <Route path="/map" element={<NeedsData><ProcessMapPage /></NeedsData>} />
        <Route path="/variants" element={<NeedsData><VariantsPage /></NeedsData>} />
        <Route path="/conformance" element={<NeedsData><ConformancePage /></NeedsData>} />
        <Route path="/kpis" element={<NeedsData><KpiPage /></NeedsData>} />
        <Route path="/students" element={<NeedsData><StudentsPage /></NeedsData>} />
        <Route path="/cohort" element={<NeedsData><CohortPage /></NeedsData>} />
        <Route path="/rootcause" element={<NeedsData><RootCausePage /></NeedsData>} />
        <Route path="/rules" element={<NeedsData><RulesPage /></NeedsData>} />
        <Route path="/selfcheck" element={<KbPage />} />
        <Route path="/data" element={<DataPage />} />
        <Route path="/data/upload" element={<UploadPage />} />
        <Route path="/data/sap" element={<RawTablesPage />} />
        <Route path="/data/live" element={<LivePage />} />
        <Route path="/course" element={<CoursePage />} />
        <Route path="/course/group/:gid" element={<CourseGroupPage />} />
        <Route path="/course/student/:user" element={<CourseStudentPage />} />
        <Route path="/course/setup" element={<CourseSetupPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  )
}
