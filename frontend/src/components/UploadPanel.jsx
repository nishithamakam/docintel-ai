import { useState, useRef } from 'react'
import {
  Upload, FileText, AlertCircle, Loader2, Trash2, Info, CheckSquare, Square,
} from 'lucide-react'
import { uploadDocument, errorMessage } from '../api/client'

const ACCEPT =
  '.pdf,.docx,.doc,.pptx,.ppt,.txt,.md,.csv,.json,.log,.py,.js,.html,.xml,.yaml,.yml,.rtf'

function UploadPanel({
  uploadedDocs,
  onUploadSuccess,
  onDeleteDoc,
  selectedDocIds,
  onToggleDoc,
  onSelectAll,
  isLoadingLibrary,
}) {
  const [isUploading, setIsUploading] = useState(false)
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [deletingId, setDeletingId] = useState(null)
  const fileInputRef = useRef(null)

  const ingest = async (files) => {
    if (!files || files.length === 0) return

    setError(null)
    setNotice(null)
    setIsUploading(true)

    const failures = []
    const duplicates = []

    for (const file of files) {
      setProgress(0)
      try {
        const result = await uploadDocument(file, setProgress)
        if (result.duplicate) duplicates.push(result.filename)
        onUploadSuccess(result)
      } catch (err) {
        failures.push(`${file.name}: ${errorMessage(err, 'Upload failed')}`)
      }
    }

    setIsUploading(false)
    setProgress(0)
    if (fileInputRef.current) fileInputRef.current.value = ''

    if (failures.length) setError(failures.join(' · '))
    if (duplicates.length) {
      setNotice(
        `${duplicates.join(', ')} ${duplicates.length === 1 ? 'was' : 'were'} ` +
        'already in your library — reused instead of re-indexing.',
      )
    }
  }

  const handleFileChange = (event) => ingest(Array.from(event.target.files || []))

  const handleDrop = (event) => {
    event.preventDefault()
    setDragging(false)
    if (isUploading) return
    ingest(Array.from(event.dataTransfer.files || []))
  }

  const handleDelete = async (docId, filename) => {
    if (!window.confirm(`Remove "${filename}" from the library?`)) return
    setError(null)
    setNotice(null)
    setDeletingId(docId)
    try {
      await onDeleteDoc(docId)
    } catch (err) {
      setError(errorMessage(err, 'Delete failed'))
    } finally {
      setDeletingId(null)
    }
  }

  const allSelected =
    uploadedDocs.length > 0 && selectedDocIds.length === uploadedDocs.length

  return (
    <aside className="upload-panel">
      <h2>Documents</h2>

      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept={ACCEPT}
        onChange={handleFileChange}
        style={{ display: 'none' }}
      />

      <div
        className={`dropzone ${dragging ? 'dropzone-active' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <button
          className="upload-btn"
          onClick={() => fileInputRef.current?.click()}
          disabled={isUploading}
        >
          {isUploading ? (
            <>
              <Loader2 size={14} strokeWidth={1.75} className="spin" />
              <span>{progress > 0 ? `Uploading ${progress}%` : 'Uploading'}</span>
            </>
          ) : (
            <>
              <Upload size={14} strokeWidth={1.75} />
              <span>Upload Files</span>
            </>
          )}
        </button>
        <p className="dropzone-hint">or drop files here</p>
        {isUploading && progress > 0 && (
          <div className="upload-progress">
            <div className="upload-progress-fill" style={{ width: `${progress}%` }} />
          </div>
        )}
      </div>

      {error && (
        <div className="error-msg">
          <AlertCircle size={14} strokeWidth={1.75} />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div className="notice-msg">
          <Info size={14} strokeWidth={1.75} />
          <span>{notice}</span>
        </div>
      )}

      <div className="doc-list">
        <div className="doc-list-head">
          <h3>Library ({uploadedDocs.length})</h3>
          {uploadedDocs.length > 1 && (
            <button
              className="select-all-btn"
              onClick={() => onSelectAll(!allSelected)}
            >
              {allSelected
                ? <Square size={11} strokeWidth={2} />
                : <CheckSquare size={11} strokeWidth={2} />}
              {allSelected ? 'None' : 'All'}
            </button>
          )}
        </div>

        {isLoadingLibrary ? (
          <p className="empty-msg">
            <Loader2 size={12} strokeWidth={1.75} className="spin" /> Loading library…
          </p>
        ) : uploadedDocs.length === 0 ? (
          <p className="empty-msg">No documents uploaded</p>
        ) : (
          <>
            <p className="doc-hint">Select documents to query</p>
            {uploadedDocs.map((doc) => {
              const isSelected = selectedDocIds.includes(doc.doc_id)
              return (
                <div
                  key={doc.doc_id}
                  className={`doc-item ${isSelected ? 'doc-item-selected' : ''}`}
                >
                  <label className="doc-item-main">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => onToggleDoc(doc.doc_id)}
                    />
                    <FileText size={14} strokeWidth={1.5} className="doc-icon" />
                    <div className="doc-info">
                      <div className="doc-name" title={doc.filename}>
                        {doc.filename}
                      </div>
                      <div className="doc-stats">
                        {doc.pages} pages · {doc.chunks} chunks
                        {doc.file_type && doc.file_type !== 'Unknown'
                          ? ` · ${doc.file_type}`
                          : ''}
                      </div>
                    </div>
                  </label>

                  <button
                    className="doc-delete"
                    onClick={() => handleDelete(doc.doc_id, doc.filename)}
                    disabled={deletingId === doc.doc_id}
                    aria-label={`Remove ${doc.filename}`}
                    title="Remove from library"
                  >
                    {deletingId === doc.doc_id
                      ? <Loader2 size={12} strokeWidth={1.9} className="spin" />
                      : <Trash2 size={12} strokeWidth={1.75} />}
                  </button>
                </div>
              )
            })}
          </>
        )}
      </div>
    </aside>
  )
}

export default UploadPanel
