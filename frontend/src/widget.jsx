import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Camera,
  CheckCircle2,
  Download,
  Heart,
  Layers,
  Loader2,
  Ruler,
  ShoppingBag,
  Sparkles,
  Upload,
  Wand2,
  X,
} from 'lucide-react'
import './index.css'

const OCCASIONS = ['Casual', 'Formal', 'Office', 'Wedding', 'Party', 'Traditional', 'Ethnic', 'Festive']
const SKIN_TONES = ['Fair / Cool', 'Light / Warm', 'Medium / Neutral', 'Olive / Warm', 'Deep / Rich']
const CUSTOM_KINDS = [
  { value: 'upper_body', label: 'Shirt / Top / T-Shirt (Unisex)' },
  { value: 'lower_body', label: 'Trousers / Jeans (Unisex)' },
  { value: 'full_body', label: 'Saree / Dress / Kurti (Female Only)' },
  { value: 'veshti_dhoti', label: 'Veshti / Dhoti (Male Only)' },
  { value: 'kids_wear', label: 'Kids Wear (Kids Only)' },
  { value: 'cap', label: 'Cap (Unisex Accessory)' },
  { value: 'handbag', label: 'Handbag (Female Exclusive)' },
  { value: 'coolers', label: 'Coolers / Sunglasses (Unisex)' },
]

function buildTransport(config) {
  const proxyUrl = (config?.proxyUrl || '').trim()
  const apiBase = (config?.serviceUrl || '').replace(/\/+$/, '')

  const makeUrl = (apiPath) => {
    const clean = apiPath.startsWith('/') ? apiPath : `/${apiPath}`
    if (proxyUrl) {
      const sep = proxyUrl.includes('?') ? '&' : '?'
      return `${proxyUrl}${sep}path=${encodeURIComponent(clean)}`
    }
    return `${apiBase}${clean}`
  }

  const getHeaders = (extra = {}) => {
    const headers = { ...extra }
    if (config?.authToken) {
      headers.Authorization = `Bearer ${config.authToken}`
    }
    return headers
  }

  return {
    makeUrl,
    async request(apiPath, options = {}) {
      const headers = getHeaders(options.headers || {})
      if (!(options.body instanceof FormData) && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json'
      }
      const res = await fetch(makeUrl(apiPath), { ...options, headers })
      const contentType = res.headers.get('content-type') || ''
      const data = contentType.includes('application/json') ? await res.json() : await res.text()
      if (!res.ok) {
        const msg = typeof data === 'object' && data?.detail ? data.detail : `Request failed (${res.status})`
        throw new Error(msg)
      }
      return data
    },
    async fetchBlobUrl(apiPath) {
      const res = await fetch(makeUrl(apiPath), { headers: getHeaders() })
      if (!res.ok) throw new Error('Image unavailable')
      const blob = await res.blob()
      return URL.createObjectURL(blob)
    },
  }
}

function ProxyImage({ transport, src, alt, className }) {
  const [url, setUrl] = useState('')
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let active = true
    let objUrl = ''
    setFailed(false)
    if (!src) {
      setUrl('')
      return undefined
    }
    if (src.startsWith('http://') || src.startsWith('https://') || src.startsWith('blob:') || src.startsWith('data:')) {
      setUrl(src)
      return undefined
    }
    transport
      .fetchBlobUrl(src)
      .then((u) => {
        if (!active) {
          URL.revokeObjectURL(u)
          return
        }
        objUrl = u
        setUrl(u)
      })
      .catch(() => {
        if (active) setFailed(true)
      })
    return () => {
      active = false
      if (objUrl) URL.revokeObjectURL(objUrl)
    }
  }, [src, transport])

  if (failed || !url) {
    return (
      <div className={`flex items-center justify-center bg-ivory text-[11px] text-taupe ${className || ''}`}>
        {failed ? 'Preview unavailable' : 'Loading...'}
      </div>
    )
  }
  return <img src={url} alt={alt || ''} className={className} />
}

function WidgetDrawer({ config, open, onClose, initialTab = 'tryon' }) {
  const transport = useMemo(() => buildTransport(config), [config])
  const [tab, setTab] = useState(initialTab)
  const [modelGender, setModelGender] = useState(
    config?.product?.target_gender === 'kids'
      ? 'kids'
      : config?.product?.target_gender === 'male'
        ? 'male'
        : 'female'
  )
  const [consent, setConsent] = useState(true)
  const [images, setImages] = useState([])
  const [activeImage, setActiveImage] = useState(null)
  const [products, setProducts] = useState([])
  const [selectedProduct, setSelectedProduct] = useState(null)
  const [selectedSize, setSelectedSize] = useState('M')
  const [pose, setPose] = useState('standing')
  const [scene, setScene] = useState('studio')
  const [job, setJob] = useState(null)
  const [customFile, setCustomFile] = useState(null)
  const [customKind, setCustomKind] = useState('upper_body')

  const [heightCm, setHeightCm] = useState('168')
  const [weightKg, setWeightKg] = useState('62')
  const [chestCm, setChestCm] = useState('92')
  const [hipCm, setHipCm] = useState('96')
  const [sizeResult, setSizeResult] = useState(null)

  const [occasion, setOccasion] = useState('Casual')
  const [preferredColor, setPreferredColor] = useState('')
  const [preferredStyle, setPreferredStyle] = useState('')
  const [recs, setRecs] = useState([])

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (open) {
      setTab(initialTab)
      setError('')
    }
  }, [open, initialTab])

  // Ensure current Magento PDP product is synced & pull Magento catalogue items compatible with active model profile
  const loadMagentoCatalog = useCallback(async () => {
    try {
      if (config?.product?.sku && config?.proxyUrl) {
        await transport
          .request('/api/plugin/magento/webhook/product-save', {
            method: 'POST',
            body: JSON.stringify(config.product),
          })
          .catch(() => null)
      }

      const [prodResp, imgResp] = await Promise.all([
        transport.request(`/api/products?limit=60&model_gender=${encodeURIComponent(modelGender)}`),
        transport.request('/api/images').catch(() => []),
      ])
      const list = prodResp?.items || []
      setProducts(list)
      if (Array.isArray(imgResp)) {
        setImages(imgResp)
        if (imgResp.length > 0 && !activeImage) {
          setActiveImage(imgResp[0])
        }
      }

      if (config?.product?.sku) {
        const matched = list.find((p) => p.magento_sku === config.product.sku || p.id === config.product.sku)
        if (matched) {
          setSelectedProduct(matched)
          if (matched.available_sizes?.length) setSelectedSize(matched.available_sizes[0])
          return
        }
      }
      if (list.length > 0) {
        setSelectedProduct((prev) => list.find((p) => p.id === prev?.id) || list[0])
      } else {
        setSelectedProduct(null)
      }
    } catch (err) {
      setError(err.message || 'Unable to connect to VESTIQ Magento plugin engine.')
    }
  }, [transport, modelGender, config?.product, config?.proxyUrl])

  useEffect(() => {
    if (open) loadMagentoCatalog()
  }, [open, loadMagentoCatalog])

  const handleUploadPortrait = async (file) => {
    if (!file) return
    if (!consent) {
      setError('Explicit customer consent is required before analyzing a portrait.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('consent_given', 'true')
      fd.append('model_gender', modelGender)
      const img = await transport.request('/api/images/upload', { method: 'POST', body: fd })
      setActiveImage(img)
      setImages((prev) => [img, ...prev.filter((i) => i.id !== img.id)])
      setNotice(`Portrait analyzed (${img.skin_tone_estimated || 'Ready for Try-On'})`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleOverrideTone = async (tone) => {
    if (!activeImage) return
    try {
      const updated = await transport.request(`/api/images/${activeImage.id}/analysis`, {
        method: 'PUT',
        body: JSON.stringify({ skin_tone_manual: tone, model_gender: modelGender }),
      })
      setActiveImage(updated)
      setNotice(`Updated visual tone profile to ${tone}`)
    } catch (err) {
      setError(err.message)
    }
  }

  const handleSizeCalc = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const targetId = selectedProduct?.id || config?.product?.sku || null
      const res = await transport.request('/api/virtual-tryon/size-recommendation', {
        method: 'POST',
        body: JSON.stringify({
          height_cm: Number(heightCm),
          weight_kg: Number(weightKg),
          chest_cm: Number(chestCm),
          hip_cm: Number(hipCm),
          product_id: targetId,
          save_to_profile: true,
        }),
      })
      setSizeResult(res)
      if (res.recommended_size) setSelectedSize(res.recommended_size)
      setNotice(`Recommended Size: ${res.recommended_size}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleRunTryOn = async () => {
    if (!activeImage) {
      setError('Upload your photograph first in step 1.')
      setTab('portrait')
      return
    }
    const productId = selectedProduct?.id || config?.product?.sku
    if (!productId) {
      setError('No synced Magento product found. Run `bin/magento vestiq:catalog:sync` or save the product in Magento.')
      return
    }
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const res = await transport.request('/api/virtual-tryon', {
        method: 'POST',
        body: JSON.stringify({
          image_id: activeImage.id,
          product_id: productId,
          selected_size: selectedSize,
          pose,
          scene,
          model_gender: modelGender,
        }),
      })
      setJob(res)
      setNotice(`Generated Virtual Try-On via ${res.provider_name}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleCustomItemTryOn = async () => {
    if (!activeImage) {
      setError('Upload your customer photograph first.')
      setTab('portrait')
      return
    }
    if (!customFile) {
      setError('Choose an image of a full, structured, and visible garment or accessory.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('file', customFile)
      fd.append('image_id', activeImage.id)
      fd.append('item_kind', customKind)
      fd.append('item_name', customFile.name)
      fd.append('selected_size', selectedSize)
      fd.append('model_gender', modelGender)
      fd.append('pose', pose)
      fd.append('scene', scene)
      const res = await transport.request('/api/virtual-tryon/custom-item', { method: 'POST', body: fd })
      setJob(res)
      setNotice(`Custom item try-on completed via ${res.provider_name}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleLayerNext = async () => {
    if (!job?.id) return
    setBusy(true)
    setError('')
    try {
      const nextImg = await transport.request(`/api/virtual-tryon/${job.id}/use-as-portrait`, { method: 'POST' })
      setActiveImage(nextImg)
      setNotice('Output promoted to active model! Select a cap, coolers, handbag, or another Magento piece to layer.')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveOutfit = async () => {
    const productId = selectedProduct?.id || config?.product?.sku
    if (!productId) return
    try {
      await transport.request('/api/users/saved-outfits', {
        method: 'POST',
        body: JSON.stringify({
          product_id: productId,
          tryon_job_id: job?.id || null,
          selected_size: selectedSize,
          notes: `Magento Store: ${config?.storeCode || 'default'}`,
        }),
      })
      setNotice('Saved try-on outfit to your Magento account wardrobe.')
    } catch (err) {
      setError(err.message)
    }
  }

  const handleDownloadResult = async () => {
    if (!job?.result_image_url) return
    try {
      const blobUrl = await transport.fetchBlobUrl(job.result_image_url)
      const a = document.createElement('a')
      a.href = blobUrl
      a.download = `vestiq-tryon-${job.id}.png`
      a.click()
      setTimeout(() => URL.revokeObjectURL(blobUrl), 1500)
    } catch (err) {
      setError(err.message)
    }
  }

  const handleRecommendations = async () => {
    setBusy(true)
    setError('')
    try {
      const res = await transport.request('/api/recommendations', {
        method: 'POST',
        body: JSON.stringify({
          image_id: activeImage?.id || null,
          occasion,
          preferred_colors: preferredColor ? [preferredColor] : [],
          preferred_style: preferredStyle || null,
          preferred_size: selectedSize || null,
          model_gender: modelGender,
          top_k: 6,
        }),
      })
      setRecs(res.recommendations || [])
      setNotice(`Matched ${(res.recommendations || []).length} items from Magento catalogue for ${occasion}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[9999] flex justify-end bg-black/50 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-xl flex-col bg-ivory text-ink shadow-2xl">
        {/* Compact Plugin Drawer Header */}
        <div className="flex items-center justify-between border-b border-sand bg-white px-5 py-3.5">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-display text-base font-semibold tracking-[0.18em]">VESTIQ</span>
              <span className="rounded-full border border-sand bg-ivory px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider text-slate">
                AI Plugin
              </span>
            </div>
            <p className="text-[11px] text-taupe">
              {config?.product?.name ? `Magento SKU: ${config.product.sku} — ${config.product.name}` : 'Connected to Magento Storefront'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-sand p-1.5 text-slate hover:bg-ivory hover:text-ink"
            aria-label="Close VESTIQ Drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Workflow Tabs & Model Profile Selector */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand bg-white px-5 py-2">
          <div className="flex flex-wrap gap-1">
            {[
              { id: 'portrait', label: 'Photo', icon: Camera },
              { id: 'tryon', label: 'Try-On', icon: Wand2 },
              { id: 'size', label: 'Size AI', icon: Ruler },
              { id: 'stylist', label: 'Stylist', icon: Sparkles },
            ].map((item) => {
              const Icon = item.icon
              const active = tab === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`flex items-center gap-1 rounded-full px-3 py-1 text-xs font-medium transition ${
                    active ? 'bg-ink text-white' : 'text-slate hover:bg-ivory'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </button>
              )
            })}
          </div>

          <select
            value={modelGender}
            onChange={(e) => setModelGender(e.target.value)}
            className="rounded-full border border-sand bg-ivory px-2.5 py-1 text-xs font-medium text-ink"
            title="Select Customer Model Type"
          >
            <option value="female">Model: Female</option>
            <option value="male">Model: Male</option>
            <option value="kids">Model: Kids Only</option>
          </select>
        </div>

        {/* Rule Validation & Status Banners */}
        {(error || notice) && (
          <div className="border-b border-sand px-5 py-2 text-xs">
            {error && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-700 font-medium">{error}</div>}
            {notice && !error && (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-800">{notice}</div>
            )}
          </div>
        )}

        {/* Active Step Content */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {tab === 'portrait' && (
            <div className="space-y-4">
              <div className="rounded-xl border border-sand bg-white p-4 space-y-3">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate">Step 1 — Upload Customer Photograph</div>
                <label className="flex items-start gap-2 text-xs text-slate">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(e) => setConsent(e.target.checked)}
                    className="mt-0.5 rounded border-sand"
                  />
                  I consent to private visual skin-tone analysis & AI garment try-on processing for my Magento session.
                </label>
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-full bg-ink px-4 py-2 text-xs font-medium text-white hover:bg-slate">
                  <Upload className="h-3.5 w-3.5" />
                  {busy ? 'Analyzing...' : 'Upload Customer Photo'}
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    className="hidden"
                    onChange={(e) => handleUploadPortrait(e.target.files?.[0])}
                  />
                </label>
              </div>

              {activeImage && (
                <div className="grid grid-cols-1 gap-4 rounded-xl border border-sand bg-white p-4 sm:grid-cols-2">
                  <ProxyImage
                    transport={transport}
                    src={activeImage.image_url}
                    alt="Customer Portrait"
                    className="h-56 w-full rounded-lg object-cover"
                  />
                  <div className="space-y-3 text-xs">
                    <div>
                      <span className="text-taupe">Model Profile:</span>{' '}
                      <span className="font-semibold uppercase">{activeImage.model_gender || modelGender}</span>
                    </div>
                    <div>
                      <span className="text-taupe">Detected Tone:</span>{' '}
                      <span className="font-semibold">{activeImage.skin_tone_manual || activeImage.skin_tone_estimated || 'Neutral'}</span>
                    </div>
                    <div>
                      <label className="mb-1 block text-taupe">Correct Skin Tone Manually</label>
                      <select
                        value={activeImage.skin_tone_manual || activeImage.skin_tone_estimated || ''}
                        onChange={(e) => handleOverrideTone(e.target.value)}
                        className="w-full rounded-lg border border-sand bg-ivory px-2.5 py-1.5"
                      >
                        {SKIN_TONES.map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() => setTab('tryon')}
                      className="w-full rounded-full bg-ink py-2 font-medium text-white hover:bg-slate"
                    >
                      Continue to Try-On →
                    </button>
                  </div>
                </div>
              )}

              {images.length > 1 && (
                <div className="rounded-xl border border-sand bg-white p-3">
                  <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-taupe">Your Uploaded Portraits</div>
                  <div className="flex gap-2 overflow-x-auto pb-1">
                    {images.slice(0, 6).map((im) => (
                      <button
                        key={im.id}
                        type="button"
                        onClick={() => setActiveImage(im)}
                        className={`shrink-0 overflow-hidden rounded-lg border-2 ${
                          activeImage?.id === im.id ? 'border-ink' : 'border-transparent'
                        }`}
                      >
                        <ProxyImage transport={transport} src={im.image_url} className="h-14 w-14 object-cover" />
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === 'tryon' && (
            <div className="space-y-4">
              <div className="rounded-xl border border-sand bg-white p-4 space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold uppercase tracking-wider text-slate">Magento Product SKU</span>
                  {selectedProduct?.magento_sku && (
                    <span className="rounded border border-sand bg-ivory px-2 py-0.5 font-mono text-[10px]">
                      {selectedProduct.magento_sku}
                    </span>
                  )}
                </div>

                {products.length > 0 ? (
                  <select
                    value={selectedProduct?.id || ''}
                    onChange={(e) => {
                      const p = products.find((x) => x.id === e.target.value)
                      setSelectedProduct(p || null)
                      if (p?.available_sizes?.length) setSelectedSize(p.available_sizes[0])
                    }}
                    className="w-full rounded-lg border border-sand bg-ivory px-3 py-2 text-xs font-medium"
                  >
                    {products.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.category} • {p.target_gender})
                      </option>
                    ))}
                  </select>
                ) : (
                  <div className="rounded-lg border border-dashed border-sand bg-ivory p-3 text-xs text-slate">
                    No synced Magento SKUs match this filter yet. Open a Magento product page or run{' '}
                    <code className="font-mono">bin/magento vestiq:catalog:sync</code>.
                  </div>
                )}

                <div className="grid grid-cols-3 gap-2 text-xs">
                  <div>
                    <label className="mb-1 block text-[11px] text-taupe">Size</label>
                    <select
                      value={selectedSize}
                      onChange={(e) => setSelectedSize(e.target.value)}
                      className="w-full rounded-lg border border-sand bg-ivory px-2.5 py-1.5"
                    >
                      {(selectedProduct?.available_sizes || ['XS', 'S', 'M', 'L', 'XL', 'XXL', 'Free Size']).map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-taupe">Pose</label>
                    <select
                      value={pose}
                      onChange={(e) => setPose(e.target.value)}
                      className="w-full rounded-lg border border-sand bg-ivory px-2.5 py-1.5"
                    >
                      <option value="standing">Standing</option>
                      <option value="editorial">Editorial</option>
                      <option value="walking">Walking</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] text-taupe">Scene</label>
                    <select
                      value={scene}
                      onChange={(e) => setScene(e.target.value)}
                      className="w-full rounded-lg border border-sand bg-ivory px-2.5 py-1.5"
                    >
                      <option value="studio">Studio</option>
                      <option value="outdoor">Outdoor</option>
                      <option value="festive">Festive</option>
                    </select>
                  </div>
                </div>

                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleRunTryOn}
                    className="flex flex-1 items-center justify-center gap-2 rounded-full bg-ink px-4 py-2.5 text-xs font-medium text-white hover:bg-slate disabled:opacity-60"
                  >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Wand2 className="h-3.5 w-3.5" />}
                    {busy ? 'Generating AI Try-On...' : 'Generate Virtual Try-On'}
                  </button>
                  {typeof config?.onAddToCart === 'function' && (selectedProduct || config?.product) && (
                    <button
                      type="button"
                      onClick={() => config.onAddToCart(selectedProduct || config.product, selectedSize)}
                      className="flex items-center gap-1.5 rounded-full border border-ink px-4 py-2.5 text-xs font-medium text-ink hover:bg-ivory"
                    >
                      <ShoppingBag className="h-3.5 w-3.5" />
                      Add Size {selectedSize} to Cart
                    </button>
                  )}
                </div>
              </div>

              {/* Structured Garment / Accessory Custom Try-On */}
              <div className="rounded-xl border border-sand bg-white p-4 space-y-2.5 text-xs">
                <div className="font-semibold">Try Custom Full Structured Garment or Accessory</div>
                <p className="text-[11px] text-taupe">
                  Folded clothes are rejected (requires full, structured, visible garments). Strict male, female, & Kids-only matching enforced.
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={customKind}
                    onChange={(e) => setCustomKind(e.target.value)}
                    className="flex-1 rounded-lg border border-sand bg-ivory px-2.5 py-1.5"
                  >
                    {CUSTOM_KINDS.map((k) => (
                      <option key={k.value} value={k.value}>
                        {k.label}
                      </option>
                    ))}
                  </select>
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    onChange={(e) => setCustomFile(e.target.files?.[0] || null)}
                    className="text-[11px]"
                  />
                  <button
                    type="button"
                    disabled={busy || !customFile}
                    onClick={handleCustomItemTryOn}
                    className="rounded-full border border-ink px-3.5 py-1.5 font-medium hover:bg-ivory disabled:opacity-50"
                  >
                    Try Custom Item
                  </button>
                </div>
              </div>

              {job && (
                <div className="rounded-xl border border-sand bg-white p-4 space-y-3">
                  <div className="flex items-center justify-between text-xs">
                    <span className="flex items-center gap-1.5 font-semibold">
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      {job.provider_name} • Size {job.selected_size}
                    </span>
                    <span className="text-taupe">{job.inference_seconds}s</span>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <div className="mb-1 text-[10px] uppercase tracking-wider text-taupe">Original Photo</div>
                      <ProxyImage transport={transport} src={activeImage?.image_url} className="h-56 w-full rounded-lg object-cover" />
                    </div>
                    <div>
                      <div className="mb-1 text-[10px] uppercase tracking-wider text-taupe">Virtual Try-On</div>
                      <ProxyImage transport={transport} src={job.result_image_url} className="h-56 w-full rounded-lg object-cover" />
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleLayerNext}
                      className="flex items-center gap-1.5 rounded-full bg-ink px-3.5 py-2 text-xs font-medium text-white hover:bg-slate"
                    >
                      <Layers className="h-3.5 w-3.5" />
                      Layer Next Piece
                    </button>
                    <button
                      type="button"
                      onClick={handleDownloadResult}
                      className="flex items-center gap-1.5 rounded-full border border-sand px-3.5 py-2 text-xs hover:border-ink"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </button>
                    <button
                      type="button"
                      onClick={handleSaveOutfit}
                      className="flex items-center gap-1.5 rounded-full border border-sand px-3.5 py-2 text-xs hover:border-ink"
                    >
                      <Heart className="h-3.5 w-3.5" />
                      Save Outfit
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === 'size' && (
            <form onSubmit={handleSizeCalc} className="rounded-xl border border-sand bg-white p-4 space-y-4 text-xs">
              <div className="font-semibold uppercase tracking-wider text-slate">AI Anthropometric Size Advisor</div>
              <p className="text-taupe">Predicts XS, S, M, L, XL, XXL, or Free Size for this Magento garment.</p>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-taupe">Height (cm)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={heightCm}
                    onChange={(e) => setHeightCm(e.target.value)}
                    className="w-full rounded-lg border border-sand bg-ivory px-3 py-2"
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-taupe">Weight (kg)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={weightKg}
                    onChange={(e) => setWeightKg(e.target.value)}
                    className="w-full rounded-lg border border-sand bg-ivory px-3 py-2"
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-taupe">Chest (cm)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={chestCm}
                    onChange={(e) => setChestCm(e.target.value)}
                    className="w-full rounded-lg border border-sand bg-ivory px-3 py-2"
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-taupe">Hip (cm)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={hipCm}
                    onChange={(e) => setHipCm(e.target.value)}
                    className="w-full rounded-lg border border-sand bg-ivory px-3 py-2"
                    required
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-full bg-ink py-2.5 font-medium text-white hover:bg-slate"
              >
                {busy ? 'Calculating...' : 'Calculate Size & Apply'}
              </button>

              {sizeResult && (
                <div className="rounded-xl border border-sand bg-ivory p-3.5 space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="text-base font-semibold">Best Fit: {sizeResult.recommended_size}</span>
                    <span className="rounded-full border border-sand bg-white px-2.5 py-0.5">BMI {sizeResult.bmi}</span>
                  </div>
                  <p className="text-slate">{sizeResult.explanation}</p>
                  <p className="text-taupe">
                    Standard: {sizeResult.ideal_standard_size} • Alternative: {sizeResult.alternative_size}
                  </p>
                </div>
              )}
            </form>
          )}

          {tab === 'stylist' && (
            <div className="space-y-4 text-xs">
              <div className="rounded-xl border border-sand bg-white p-4 space-y-3">
                <div className="font-semibold uppercase tracking-wider text-slate">Occasion & Style Recommender (Magento Catalog)</div>
                <div className="grid grid-cols-3 gap-2">
                  <select
                    value={occasion}
                    onChange={(e) => setOccasion(e.target.value)}
                    className="rounded-lg border border-sand bg-ivory px-2.5 py-2"
                  >
                    {OCCASIONS.map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    placeholder="Color"
                    value={preferredColor}
                    onChange={(e) => setPreferredColor(e.target.value)}
                    className="rounded-lg border border-sand bg-ivory px-2.5 py-2"
                  />
                  <input
                    type="text"
                    placeholder="Style"
                    value={preferredStyle}
                    onChange={(e) => setPreferredStyle(e.target.value)}
                    className="rounded-lg border border-sand bg-ivory px-2.5 py-2"
                  />
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleRecommendations}
                  className="w-full rounded-full bg-ink py-2.5 font-medium text-white hover:bg-slate"
                >
                  {busy ? 'Matching Magento Catalog...' : 'Get AI Outfit Recommendations'}
                </button>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {recs.map((rec) => (
                  <div key={rec.product.id} className="rounded-xl border border-sand bg-white p-3 space-y-2">
                    <ProxyImage transport={transport} src={rec.product.image_url} className="h-40 w-full rounded-lg object-cover" />
                    <div className="flex items-start justify-between gap-2">
                      <div className="font-semibold">{rec.product.name}</div>
                      <span className="shrink-0 rounded-full border border-sand bg-ivory px-2 py-0.5 text-[10px] font-semibold">
                        {Math.round(rec.compatibility_score * 100)}%
                      </span>
                    </div>
                    <p className="text-[11px] text-slate">{rec.explanation}</p>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedProduct(rec.product)
                        if (rec.product.available_sizes?.length) setSelectedSize(rec.product.available_sizes[0])
                        setTab('tryon')
                      }}
                      className="w-full rounded-full bg-ink py-1.5 text-[11px] font-medium text-white hover:bg-slate"
                    >
                      Try This On
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function VestIQWidgetHost({ config }) {
  const [open, setOpen] = useState(Boolean(config?.defaultOpen))
  const [initialTab, setInitialTab] = useState(config?.initialTab || 'tryon')

  return (
    <div className="vestiq-widget-root font-sans">
      {config?.mode === 'pdp' ? (
        <div className="my-2.5 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setInitialTab('tryon')
              setOpen(true)
            }}
            className="inline-flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 text-xs font-medium text-white hover:bg-slate"
          >
            <Wand2 className="h-3.5 w-3.5" />
            Virtual Try-On
          </button>
          <button
            type="button"
            onClick={() => {
              setInitialTab('size')
              setOpen(true)
            }}
            className="inline-flex items-center gap-1.5 rounded-full border border-ink bg-white px-3.5 py-2 text-xs font-medium text-ink hover:bg-ivory"
          >
            <Ruler className="h-3.5 w-3.5" />
            Find My Size
          </button>
          <button
            type="button"
            onClick={() => {
              setInitialTab('stylist')
              setOpen(true)
            }}
            className="inline-flex items-center gap-1.5 rounded-full border border-sand bg-ivory px-3.5 py-2 text-xs font-medium text-slate hover:border-ink hover:text-ink"
          >
            <Sparkles className="h-3.5 w-3.5" />
            AI Stylist
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => {
            setInitialTab('stylist')
            setOpen(true)
          }}
          className="fixed bottom-6 right-6 z-[9990] flex items-center gap-2 rounded-full bg-ink px-5 py-3 text-xs font-medium text-white shadow-xl transition hover:scale-[1.02] hover:bg-slate"
        >
          <Sparkles className="h-4 w-4" />
          VESTIQ AI Stylist
        </button>
      )}

      <WidgetDrawer config={config} open={open} onClose={() => setOpen(false)} initialTab={initialTab} />
    </div>
  )
}

const mountedRoots = new WeakMap()

export function mount(options = {}) {
  const target =
    typeof options.mountSelector === 'string'
      ? document.querySelector(options.mountSelector)
      : options.mountElement || document.body.appendChild(document.createElement('div'))

  if (!target) return null
  let root = mountedRoots.get(target)
  if (!root) {
    root = createRoot(target)
    mountedRoots.set(target, root)
  }
  root.render(<VestIQWidgetHost config={options} />)
  return {
    unmount: () => {
      root.unmount()
      mountedRoots.delete(target)
    },
  }
}

if (typeof window !== 'undefined') {
  window.VestIQWidget = { mount }
  window.dispatchEvent(new CustomEvent('vestiq:sdk-ready'))
}
