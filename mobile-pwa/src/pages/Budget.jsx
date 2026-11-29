import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useApi } from '../hooks/useApi'
import { Badge, EmptyState, ErrorBanner, InfoBox, PageLoader, SectionTitle } from '../components/UI'
import TopBar from '../components/TopBar'
import BottomNav from '../components/BottomNav'

const CURRENCY_SYM = {
  INR: '₹', USD: '$', EUR: '€', GBP: '£', AED: 'AED ', SGD: 'S$', AUD: 'A$', CAD: 'C$', JPY: '¥',
}
const CATEGORY_GROUPS = [
  { key: 'transportation', label: 'Transportation' },
  { key: 'accommodation',  label: 'Accommodation' },
  { key: 'food',           label: 'Food & Daily Expenses' },
  { key: 'activity',       label: 'Activities & Attractions' },
  { key: 'additional',     label: 'Additional Expenses' },
]
const SUBCATEGORIES = {
  transportation: ['Flight', 'Train', 'Bus', 'Cab', 'Personal vehicle', 'Local transport', 'Other'],
  accommodation:  ['Hotel', 'Hostel', 'Homestay', 'Guest House', 'Resort', 'Serviced Apartment', 'Other'],
  food:           ['Breakfast', 'Lunch', 'Dinner', 'Snacks', 'Water', 'Other daily expenses'],
  activity:       ['Tourist Attraction', 'Guided Tour / Activity', 'Museum / Heritage', 'Cultural Event', 'Other activity'],
  additional:     ['Shopping', 'Emergency reserve', 'Medical expenses', 'Miscellaneous expenses', 'Other costs'],
}
const PAYMENT_METHODS = ['UPI', 'Credit Card', 'Debit Card', 'Cash', 'Net Banking', 'Digital Wallet', 'Other']
const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD', 'CAD', 'JPY']

function fmtMoney(val, currency = 'INR') {
  const sym = CURRENCY_SYM[currency] ?? `${currency} `
  return `${sym}${Number(val ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`
}

export default function Budget() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tripFilter = searchParams.get('trip')
  const budgetParam = searchParams.get('id')

  const { data: budgets, loading, error, run: reloadBudgets } = useApi(() => api.get('/api/budgets'))
  const { data: trips } = useApi(() => api.get('/api/trips'))

  const [selectedId, setSelectedId] = useState(budgetParam ? Number(budgetParam) : null)
  const [detail, setDetail]         = useState(null)
  const [detailLoad, setDetailLoad] = useState(false)
  const [actionErr, setActionErr]   = useState('')
  const [tab, setTab]               = useState('overview') // overview | planned | actual
  const [showNewBudget, setShowNewBudget] = useState(false)

  // Filters for actual expenses
  const [catFilter, setCatFilter] = useState('')
  const [payFilter, setPayFilter] = useState('')

  // Auto-select budget matching ?trip= or first budget
  useEffect(() => {
    if (!budgets?.length) return
    if (budgetParam && budgets.some(b => b.id === Number(budgetParam))) {
      setSelectedId(Number(budgetParam))
      return
    }
    if (tripFilter) {
      const match = budgets.find(b => b.trip_id === Number(tripFilter))
      if (match) { setSelectedId(match.id); return }
    }
    if (!selectedId || !budgets.some(b => b.id === selectedId)) {
      setSelectedId(budgets[0].id)
    }
  }, [budgets, tripFilter, budgetParam, selectedId])

  useEffect(() => {
    if (!selectedId) { setDetail(null); return }
    let cancelled = false
    setDetailLoad(true)
    api.get(`/api/budgets/${selectedId}`)
      .then(d => { if (!cancelled) setDetail(d) })
      .catch(e => { if (!cancelled) setActionErr(e.message) })
      .finally(() => { if (!cancelled) setDetailLoad(false) })
    return () => { cancelled = true }
  }, [selectedId])

  async function refreshAll(newId) {
    await reloadBudgets()
    const target = newId ?? selectedId
    if (target) {
      const d = await api.get(`/api/budgets/${target}`)
      setDetail(d)
    }
  }

  async function handleDuplicate() {
    if (!detail) return
    setActionErr('')
    try {
      const copy = await api.post(`/api/budgets/${detail.id}/duplicate`, { name: `${detail.name} (Copy)` })
      await reloadBudgets()
      setSelectedId(copy.id)
      setDetail(copy)
    } catch (e) {
      setActionErr(e.message)
    }
  }

  async function handleDeleteBudget() {
    if (!detail || !confirm(`Delete budget "${detail.name}"?`)) return
    setActionErr('')
    try {
      await api.delete(`/api/budgets/${detail.id}`)
      setDetail(null)
      setSelectedId(null)
      setSearchParams({})
      await reloadBudgets()
    } catch (e) {
      setActionErr(e.message)
    }
  }

  if (loading) return <PageLoader />

  const summary = detail?.summary ?? {}
  const curr = detail?.preferred_currency ?? 'INR'
  const filteredActual = (detail?.actual_expenses ?? []).filter(e => {
    if (catFilter && e.category_group !== catFilter) return false
    if (payFilter && e.payment_method !== payFilter) return false
    return true
  })

  return (
    <div className="page">
      <TopBar
        title="Budget & Expenses"
        subtitle={detail ? `${detail.destination_name || detail.name} · ${curr}` : 'Manage trip budgets'}
        action={
          <button
            onClick={() => setShowNewBudget(v => !v)}
            className="bg-teal/20 hover:bg-teal/30 text-teal-light text-xs font-bold px-3 py-2 rounded-xl transition-colors"
          >
            {showNewBudget ? 'Close' : '+ Budget'}
          </button>
        }
      />

      <div className="page-content">
        <ErrorBanner message={error || actionErr} onDismiss={() => setActionErr('')} />

        {showNewBudget && (
          <NewBudgetForm
            trips={trips ?? []}
            onCreated={async (created) => {
              setShowNewBudget(false)
              await reloadBudgets()
              setSelectedId(created.id)
              setDetail(created)
            }}
            onError={setActionErr}
          />
        )}

        {!budgets?.length ? (
          <EmptyState
            icon="💰"
            title="No budgets yet"
            body="Create a trip or standalone budget to plan costs and track actual expenses."
            action={
              <button onClick={() => setShowNewBudget(true)} className="btn-primary">
                + Create Budget
              </button>
            }
          />
        ) : (
          <>
            {/* Budget selector */}
            <div className="mt-3">
              <label className="label">Active Budget</label>
              <select
                className="select"
                value={selectedId ?? ''}
                onChange={e => setSelectedId(Number(e.target.value))}
              >
                {budgets.map(b => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({b.preferred_currency} {Number(b.available_budget).toLocaleString()})
                  </option>
                ))}
              </select>
            </div>

            {detailLoad && !detail ? (
              <div className="py-12 text-center text-sm text-gray-400">Loading budget details…</div>
            ) : detail && (
              <>
                {/* Summary KPIs */}
                <div className="grid grid-cols-2 gap-3 mt-4">
                  <div className="card">
                    <p className="text-xs text-gray-500">Available Budget</p>
                    <p className="text-lg font-extrabold text-navy mt-0.5">{fmtMoney(detail.available_budget, curr)}</p>
                    <p className="text-[11px] text-gray-400 mt-0.5">{detail.num_days}d · {detail.num_travellers} traveller(s)</p>
                  </div>
                  <div className="card">
                    <p className="text-xs text-gray-500">Actual Spent</p>
                    <p className={`text-lg font-extrabold mt-0.5 ${summary.remaining_budget < 0 ? 'text-risk' : 'text-teal-dark'}`}>
                      {fmtMoney(summary.total_actual_expenses, curr)}
                    </p>
                    <p className="text-[11px] text-gray-400 mt-0.5">{summary.budget_utilization_pct ?? 0}% utilized</p>
                  </div>
                  <div className="card">
                    <p className="text-xs text-gray-500">Planned Total</p>
                    <p className="text-base font-bold text-lavender-dark mt-0.5">{fmtMoney(summary.total_estimated_trip_cost, curr)}</p>
                    <p className="text-[11px] text-gray-400 mt-0.5">{fmtMoney(summary.cost_per_day, curr)}/day</p>
                  </div>
                  <div className="card">
                    <p className="text-xs text-gray-500">Remaining</p>
                    <p className={`text-base font-bold mt-0.5 ${summary.remaining_budget < 0 ? 'text-risk' : 'text-safe'}`}>
                      {fmtMoney(summary.remaining_budget, curr)}
                    </p>
                    <p className="text-[11px] text-gray-400 mt-0.5">{fmtMoney(summary.actual_cost_per_person, curr)}/person</p>
                  </div>
                </div>

                {/* Progress bar */}
                {detail.available_budget > 0 && (
                  <div className="card mt-3">
                    <div className="flex justify-between text-xs font-semibold mb-1.5">
                      <span className="text-navy">Budget Utilization</span>
                      <span className={summary.budget_utilization_pct >= 100 ? 'text-risk' : summary.budget_utilization_pct >= 80 ? 'text-caution' : 'text-teal'}>
                        {summary.budget_utilization_pct}%
                      </span>
                    </div>
                    <div className="w-full h-2.5 bg-gray-100 rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all ${
                          summary.budget_utilization_pct >= 100 ? 'bg-risk'
                            : summary.budget_utilization_pct >= 80 ? 'bg-caution'
                            : 'bg-teal'
                        }`}
                        style={{ width: `${Math.min(100, summary.budget_utilization_pct ?? 0)}%` }}
                      />
                    </div>
                  </div>
                )}

                {/* Alerts */}
                {summary.alerts?.length > 0 && (
                  <div className="space-y-2 mt-3">
                    {summary.alerts.map((al, i) => (
                      <InfoBox
                        key={i}
                        variant={al.severity === 'critical' ? 'error' : al.severity === 'warning' ? 'warn' : 'info'}
                      >
                        {al.message}
                      </InfoBox>
                    ))}
                  </div>
                )}

                {/* Sub-tabs */}
                <div className="grid grid-cols-3 gap-2 mt-4 bg-white p-1 rounded-xl border border-gray-100">
                  {[
                    { id: 'overview', label: 'Breakdown' },
                    { id: 'planned',  label: `Planned (${detail.planned_expenses?.length ?? 0})` },
                    { id: 'actual',   label: `Expenses (${detail.actual_expenses?.length ?? 0})` },
                  ].map(t => (
                    <button
                      key={t.id}
                      onClick={() => setTab(t.id)}
                      className={`py-2 rounded-lg text-xs font-semibold transition-colors ${
                        tab === t.id ? 'bg-navy text-white shadow-sm' : 'text-gray-500 hover:text-navy'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>

                {/* Tab 1: Overview / Category Breakdown & Budget Actions */}
                {tab === 'overview' && (
                  <div className="mt-4 space-y-3">
                    <SectionTitle>Category Comparison</SectionTitle>
                    {(summary.category_comparison ?? []).map(row => (
                      <div key={row.category_group} className="card py-3">
                        <div className="flex justify-between items-center">
                          <span className="font-semibold text-sm text-navy">{row.category}</span>
                          <span className={`text-xs font-bold ${row.difference < 0 ? 'text-risk' : 'text-safe'}`}>
                            {row.difference >= 0 ? `+${fmtMoney(row.difference, curr)} left` : `${fmtMoney(Math.abs(row.difference), curr)} over`}
                          </span>
                        </div>
                        <div className="flex justify-between text-xs text-gray-500 mt-1">
                          <span>Planned: {fmtMoney(row.planned, curr)}</span>
                          <span>Actual: {fmtMoney(row.actual, curr)}</span>
                        </div>
                      </div>
                    ))}

                    <BudgetEditCard
                      detail={detail}
                      onUpdated={async (upd) => { setDetail(upd); await reloadBudgets() }}
                      onError={setActionErr}
                    />

                    <div className="grid grid-cols-2 gap-3 pt-1">
                      <button onClick={handleDuplicate} className="btn-secondary text-sm py-2.5">
                        Duplicate Budget
                      </button>
                      <button onClick={handleDeleteBudget} className="btn-danger py-2.5 text-sm">
                        Delete Budget
                      </button>
                    </div>
                  </div>
                )}

                {/* Tab 2: Planned Expenses */}
                {tab === 'planned' && (
                  <div className="mt-4 space-y-4">
                    <AddPlannedExpenseForm
                      budgetId={detail.id}
                      currency={curr}
                      onAdded={async (res) => { setDetail(res.budget); await reloadBudgets() }}
                      onError={setActionErr}
                    />

                    <SectionTitle>Planned Line Items</SectionTitle>
                    {!detail.planned_expenses?.length ? (
                      <div className="card text-center py-6 text-sm text-gray-500">
                        No planned items added yet.
                      </div>
                    ) : (
                      <div className="space-y-2.5">
                        {detail.planned_expenses.map(item => (
                          <div key={item.id} className="card py-3">
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0">
                                <p className="font-semibold text-sm text-navy truncate">{item.item_name}</p>
                                <p className="text-xs text-gray-500 mt-0.5">
                                  {item.category_group} · {item.subcategory}
                                  {item.location ? ` · ${item.location}` : ''}
                                </p>
                                {item.notes && <p className="text-[11px] text-gray-400 mt-1">{item.notes}</p>}
                              </div>
                              <div className="text-right shrink-0">
                                <p className="font-bold text-sm text-navy">{fmtMoney(item.amount, curr)}</p>
                                <button
                                  onClick={async () => {
                                    try {
                                      const upd = await api.delete(`/api/planned-expenses/${item.id}`)
                                      setDetail(upd)
                                      await reloadBudgets()
                                    } catch (e) { setActionErr(e.message) }
                                  }}
                                  className="text-[11px] font-semibold text-risk hover:underline mt-1"
                                >
                                  Delete
                                </button>
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Tab 3: Actual Expenses Tracker */}
                {tab === 'actual' && (
                  <div className="mt-4 space-y-4">
                    <AddActualExpenseForm
                      budgetId={detail.id}
                      currency={curr}
                      onAdded={async (res) => { setDetail(res.budget); await reloadBudgets() }}
                      onError={setActionErr}
                    />

                    <div className="card space-y-2">
                      <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Filter Expenses</p>
                      <div className="grid grid-cols-2 gap-2">
                        <select className="select text-xs py-2" value={catFilter} onChange={e => setCatFilter(e.target.value)}>
                          <option value="">All Categories</option>
                          {CATEGORY_GROUPS.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
                        </select>
                        <select className="select text-xs py-2" value={payFilter} onChange={e => setPayFilter(e.target.value)}>
                          <option value="">All Payment Methods</option>
                          {PAYMENT_METHODS.map(p => <option key={p} value={p}>{p}</option>)}
                        </select>
                      </div>
                    </div>

                    <SectionTitle>Recorded Expenses ({filteredActual.length})</SectionTitle>
                    {!filteredActual.length ? (
                      <div className="card text-center py-6 text-sm text-gray-500">
                        No expenses recorded matching your filter.
                      </div>
                    ) : (
                      <div className="space-y-2.5">
                        {filteredActual.map(exp => (
                          <ActualExpenseCard
                            key={exp.id}
                            expense={exp}
                            currency={curr}
                            onUpdated={async (upd) => { setDetail(upd); await reloadBudgets() }}
                            onError={setActionErr}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
      <BottomNav />
    </div>
  )
}

function NewBudgetForm({ trips, onCreated, onError }) {
  const today = new Date().toISOString().slice(0, 10)
  const [form, setForm] = useState({
    name: '', trip_id: '', origin_name: '', destination_name: '',
    departure_date: today, return_date: today,
    num_travellers: 1, available_budget: 15000, preferred_currency: 'INR',
  })
  const [saving, setSaving] = useState(false)
  const set = k => e => setForm(f => ({ ...f, [k]: e.target.value }))

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    try {
      const payload = {
        ...form,
        trip_id: form.trip_id ? Number(form.trip_id) : null,
        num_travellers: Number(form.num_travellers || 1),
        available_budget: Number(form.available_budget || 0),
      }
      const created = await api.post('/api/budgets', payload)
      await onCreated(created)
    } catch (err) {
      onError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="card mt-3 space-y-3 border-teal/30">
      <p className="text-xs font-bold text-teal-dark uppercase tracking-wider">Create New Budget</p>
      <input className="input" placeholder="Budget Name *" value={form.name} onChange={set('name')} required />
      {trips.length > 0 && (
        <select className="select" value={form.trip_id} onChange={set('trip_id')}>
          <option value="">Standalone (No linked trip)</option>
          {trips.map(t => <option key={t.id} value={t.id}>Link to: {t.title}</option>)}
        </select>
      )}
      <div className="grid grid-cols-2 gap-2">
        <input className="input" placeholder="Origin" value={form.origin_name} onChange={set('origin_name')} />
        <input className="input" placeholder="Destination" value={form.destination_name} onChange={set('destination_name')} />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <input type="date" className="input" value={form.departure_date} onChange={set('departure_date')} />
        <input type="date" className="input" value={form.return_date} onChange={set('return_date')} />
      </div>
      <div className="grid grid-cols-3 gap-2">
        <input type="number" className="input" placeholder="Budget" min={0} value={form.available_budget} onChange={set('available_budget')} />
        <select className="select" value={form.preferred_currency} onChange={set('preferred_currency')}>
          {CURRENCIES.map(c => <option key={c}>{c}</option>)}
        </select>
        <input type="number" className="input" placeholder="Travellers" min={1} value={form.num_travellers} onChange={set('num_travellers')} />
      </div>
      <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
        {saving ? 'Creating…' : 'Create Budget'}
      </button>
    </form>
  )
}

function BudgetEditCard({ detail, onUpdated, onError }) {
  const [open, setOpen] = useState(false)
  const [avail, setAvail] = useState(detail.available_budget)
  const [trav, setTrav] = useState(detail.num_travellers)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setAvail(detail.available_budget)
    setTrav(detail.num_travellers)
  }, [detail])

  if (!open) {
    return (
      <button onClick={() => setOpen(true)} className="card w-full text-left text-sm font-semibold text-teal hover:bg-teal/5">
        ✏️ Edit Budget Limit &amp; Travellers
      </button>
    )
  }

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault()
        setSaving(true)
        try {
          const upd = await api.put(`/api/budgets/${detail.id}`, {
            available_budget: Number(avail),
            num_travellers: Number(trav),
          })
          setOpen(false)
          await onUpdated(upd)
        } catch (err) {
          onError(err.message)
        } finally {
          setSaving(false)
        }
      }}
      className="card space-y-3"
    >
      <div className="flex justify-between items-center">
        <span className="text-xs font-bold uppercase text-navy-lighter">Update Budget Settings</span>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-gray-400">Cancel</button>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="label">Available Budget</label>
          <input type="number" className="input" min={0} value={avail} onChange={e => setAvail(e.target.value)} />
        </div>
        <div>
          <label className="label">Travellers</label>
          <input type="number" className="input" min={1} value={trav} onChange={e => setTrav(e.target.value)} />
        </div>
      </div>
      <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
        {saving ? 'Saving…' : 'Save Changes'}
      </button>
    </form>
  )
}

function AddPlannedExpenseForm({ budgetId, currency, onAdded, onError }) {
  const [cg, setCg] = useState('transportation')
  const [sub, setSub] = useState(SUBCATEGORIES.transportation[0])
  const [name, setName] = useState('')
  const [amount, setAmount] = useState('')
  const [loc, setLoc] = useState('')
  const [saving, setSaving] = useState(false)

  function onGroupChange(val) {
    setCg(val)
    setSub(SUBCATEGORIES[val][0])
  }

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    try {
      const res = await api.post(`/api/budgets/${budgetId}/planned-expenses`, {
        category_group: cg,
        subcategory: sub,
        item_name: name,
        amount: Number(amount || 0),
        location: loc,
      })
      setName('')
      setAmount('')
      setLoc('')
      await onAdded(res)
    } catch (err) {
      onError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="card space-y-3">
      <p className="text-xs font-bold text-navy-lighter uppercase tracking-wider">Add Planned Cost ({currency})</p>
      <div className="grid grid-cols-2 gap-2">
        <select className="select" value={cg} onChange={e => onGroupChange(e.target.value)}>
          {CATEGORY_GROUPS.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
        <select className="select" value={sub} onChange={e => setSub(e.target.value)}>
          {SUBCATEGORIES[cg].map(s => <option key={s}>{s}</option>)}
        </select>
      </div>
      <input className="input" placeholder="Item name (e.g. Return Train Ticket) *" value={name} onChange={e => setName(e.target.value)} required />
      <div className="grid grid-cols-2 gap-2">
        <input type="number" className="input" placeholder="Amount *" min={0} step="0.01" value={amount} onChange={e => setAmount(e.target.value)} required />
        <input className="input" placeholder="Location (optional)" value={loc} onChange={e => setLoc(e.target.value)} />
      </div>
      <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
        {saving ? 'Adding…' : '+ Add Planned Cost'}
      </button>
    </form>
  )
}

function AddActualExpenseForm({ budgetId, currency, onAdded, onError }) {
  const today = new Date().toISOString().slice(0, 10)
  const [cg, setCg] = useState('food')
  const [name, setName] = useState('')
  const [amount, setAmount] = useState('')
  const [expDate, setExpDate] = useState(today)
  const [pay, setPay] = useState('UPI')
  const [notes, setNotes] = useState('')
  const [saving, setSaving] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    try {
      const res = await api.post(`/api/budgets/${budgetId}/actual-expenses`, {
        expense_name: name,
        category_group: cg,
        amount: Number(amount),
        expense_date: expDate,
        payment_method: pay,
        notes,
      })
      setName('')
      setAmount('')
      setNotes('')
      await onAdded(res)
    } catch (err) {
      onError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} className="card space-y-3 border-teal/20">
      <p className="text-xs font-bold text-teal-dark uppercase tracking-wider">Log Actual Expense ({currency})</p>
      <input className="input" placeholder="Expense description (e.g. Airport Taxi) *" value={name} onChange={e => setName(e.target.value)} required />
      <div className="grid grid-cols-2 gap-2">
        <input type="number" className="input" placeholder="Amount *" min="0.01" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} required />
        <input type="date" className="input" value={expDate} onChange={e => setExpDate(e.target.value)} required />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <select className="select" value={cg} onChange={e => setCg(e.target.value)}>
          {CATEGORY_GROUPS.map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
        <select className="select" value={pay} onChange={e => setPay(e.target.value)}>
          {PAYMENT_METHODS.map(p => <option key={p}>{p}</option>)}
        </select>
      </div>
      <input className="input" placeholder="Notes (optional)" value={notes} onChange={e => setNotes(e.target.value)} />
      <button type="submit" disabled={saving} className="btn-primary py-2.5 text-sm">
        {saving ? 'Logging…' : '+ Record Expense'}
      </button>
    </form>
  )
}

function ActualExpenseCard({ expense, currency, onUpdated, onError }) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(expense.expense_name)
  const [amount, setAmount] = useState(expense.amount)
  const [pay, setPay] = useState(expense.payment_method)
  const [saving, setSaving] = useState(false)

  if (editing) {
    return (
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          setSaving(true)
          try {
            const upd = await api.put(`/api/actual-expenses/${expense.id}`, {
              expense_name: name,
              amount: Number(amount),
              payment_method: pay,
            })
            setEditing(false)
            await onUpdated(upd)
          } catch (err) {
            onError(err.message)
          } finally {
            setSaving(false)
          }
        }}
        className="card space-y-2"
      >
        <input className="input" value={name} onChange={e => setName(e.target.value)} required />
        <div className="grid grid-cols-2 gap-2">
          <input type="number" className="input" min="0.01" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} required />
          <select className="select" value={pay} onChange={e => setPay(e.target.value)}>
            {PAYMENT_METHODS.map(p => <option key={p}>{p}</option>)}
          </select>
        </div>
        <div className="flex gap-2">
          <button type="submit" disabled={saving} className="btn-primary py-2 text-xs flex-1">Save</button>
          <button type="button" onClick={() => setEditing(false)} className="btn-ghost text-xs">Cancel</button>
        </div>
      </form>
    )
  }

  return (
    <div className="card py-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-semibold text-sm text-navy truncate">{expense.expense_name}</p>
          <div className="flex flex-wrap items-center gap-1.5 mt-1">
            <Badge variant="purple">{expense.category_group}</Badge>
            <Badge variant="gray">{expense.payment_method}</Badge>
            <span className="text-[11px] text-gray-400">{expense.expense_date}</span>
          </div>
          {expense.notes && <p className="text-[11px] text-gray-400 mt-1">{expense.notes}</p>}
        </div>
        <div className="text-right shrink-0">
          <p className="font-bold text-sm text-navy">{fmtMoney(expense.amount, currency)}</p>
          <div className="flex gap-2 justify-end mt-1">
            <button onClick={() => setEditing(true)} className="text-[11px] font-semibold text-teal hover:underline">
              Edit
            </button>
            <button
              onClick={async () => {
                try {
                  const upd = await api.delete(`/api/actual-expenses/${expense.id}`)
                  await onUpdated(upd)
                } catch (e) { onError(e.message) }
              }}
              className="text-[11px] font-semibold text-risk hover:underline"
            >
              Delete
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
