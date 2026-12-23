import { useEffect, useState } from 'react'
import { Select } from 'antd'
import { api } from '../api'

export default function ListingCategorySelect({ value, onChange, width }: {
  value?: string; onChange?: (value: string | undefined) => void; width?: number
}) {
  const [categories, setCategories] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [failed, setFailed] = useState(false)

  const load = () => {
    setLoading(true)
    api.listingCategories().then(items => {
      setCategories(items)
      setFailed(false)
    }).catch(() => setFailed(true)).finally(() => setLoading(false))
  }
  useEffect(load, [])

  return <Select showSearch allowClear aria-label="类目" value={value || undefined} onChange={onChange}
    style={{ width: width || '100%' }} options={categories.map(category => ({ value: category, label: category }))}
    loading={loading} status={failed ? 'error' : undefined} onDropdownVisibleChange={open => {
      if (open && failed && !loading) load()
    }} placeholder={failed ? '类目读取失败，展开重试' : '选择类目'} />
}
