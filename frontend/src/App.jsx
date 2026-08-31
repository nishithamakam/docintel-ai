import { useState, useEffect, useCallback } from 'react'
import { Sparkles, AlertCircle } from 'lucide-react'
import UploadPanel from './components/UploadPanel'
import ChatWindow from './components/ChatWindow'
import SourceViewer from './components/SourceViewer'
import { listDocuments, deleteDocument, errorMessage } from './api/client'

function App() {
  const [uploadedDocs, setUploadedDocs] = useState([])
  const [sources, setSources] = useState([])
  const [selectedDocIds, setSelectedDocIds] = useState([])
  const [isLoadingLibrary, setIsLoadingLibrary] = useState(true)
  const [libraryError, setLibraryError] = useState(null)

  // The index is the source of truth, so restore the library on load.
  // Without this, a refresh showed an empty panel while the chunks were
  // still sitting in FAISS.
  useEffect(() => {
    let cancelled = false

    listDocuments()
      .then((data) => {
        if (cancelled) return
        setUploadedDocs(data.documents)
        setSelectedDocIds(data.documents.map((d) => d.doc_id))
      })
      .catch((err) => {
        if (cancelled) return
        setLibraryError(
          `${errorMessage(err, 'Could not reach the backend')} — is the API running on port 8000?`,
        )
      })
      .finally(() => {
        if (!cancelled) setIsLoadingLibrary(false)
      })

    return () => {
      cancelled = true
    }
  }, [])

  const handleUploadSuccess = useCallback((newDoc) => {
    setUploadedDocs((prev) => {
      // A duplicate upload returns the existing doc — do not add it twice
      if (prev.some((d) => d.doc_id === newDoc.doc_id)) return prev
      return [newDoc, ...prev]
    })
    setSelectedDocIds((prev) =>
      prev.includes(newDoc.doc_id) ? prev : [...prev, newDoc.doc_id],
    )
  }, [])

  const handleDeleteDoc = useCallback(async (docId) => {
    await deleteDocument(docId)
    setUploadedDocs((prev) => prev.filter((d) => d.doc_id !== docId))
    setSelectedDocIds((prev) => prev.filter((id) => id !== docId))
    // Citations may point at the document that just went away
    setSources((prev) => prev.length ? [] : prev)
  }, [])

  const handleToggleDoc = useCallback((docId) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId)
        ? prev.filter((id) => id !== docId)
        : [...prev, docId],
    )
  }, [])

  const handleSelectAll = useCallback((selectAll) => {
    setSelectedDocIds(selectAll ? uploadedDocs.map((d) => d.doc_id) : [])
  }, [uploadedDocs])

  return (
    <div className="app-layout">
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark">
            <Sparkles size={16} strokeWidth={2} />
          </div>
          <h1>Document Intelligence</h1>
        </div>
        <span className="app-subtitle">AI-powered insights from your documents</span>
      </header>

      {libraryError && (
        <div className="app-banner">
          <AlertCircle size={13} strokeWidth={1.9} />
          <span>{libraryError}</span>
        </div>
      )}

      <div className="app-main">
        <UploadPanel
          uploadedDocs={uploadedDocs}
          onUploadSuccess={handleUploadSuccess}
          onDeleteDoc={handleDeleteDoc}
          selectedDocIds={selectedDocIds}
          onToggleDoc={handleToggleDoc}
          onSelectAll={handleSelectAll}
          isLoadingLibrary={isLoadingLibrary}
        />

        <ChatWindow
          onSourcesUpdate={setSources}
          hasDocuments={uploadedDocs.length > 0}
          selectedDocIds={selectedDocIds}
        />

        <SourceViewer sources={sources} />
      </div>
    </div>
  )
}

export default App
