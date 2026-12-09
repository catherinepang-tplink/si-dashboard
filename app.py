import streamlit as st
import streamlit.components.v1 as components
import json
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import calendar
import io

st.set_page_config(page_title='SI & SO Dashboard', layout='wide')
ROOT = Path(__file__).parent

def norm(s):
    return s.fillna('').astype(str).str.strip().str.replace(r'\s+', ' ', regex=True).str.upper()

@st.cache_data
def load_published(data):
    return pd.read_parquet(io.BytesIO(data))

mode=st.sidebar.radio('Dashboard type',['SI','SO'])
sales_label='Gross SI' if mode=='SI' else 'Net Sales'
if mode=='SI':
    st.title('U.S. Gross SI Dashboard')
    st.sidebar.header('Data settings')
    if st.sidebar.button('Refresh data'):
        st.cache_data.clear()
        st.rerun()
    try:
        d=load_published((ROOT/'publish_data'/'SI.parquet').read_bytes())
        report_date=d.ReportDate.iloc[0].date()
        date_col=d.AccountingDate.iloc[0]
        seen={pd.Period(p,freq='M') for p in d.Periods.iloc[0].split(';') if p}
        invalid_count=int(d.InvalidRows.iloc[0])
    except Exception as e:
        st.error(f'Published data unavailable: {e}')
        st.stop()
    cutoff=st.sidebar.date_input('Data as of',report_date,max_value=report_date)
    st.caption(f'Data as of: {cutoff:%m/%d/%Y} | Based on {date_col}')
    if invalid_count: st.warning(f'{invalid_count:,} invalid source rows excluded during preparation.')
    d=d[d.Date.dt.date<=cutoff].copy()
    options = ['U.S. Gross SI','Ecom Gross SI','Retail Gross SI','B2B Gross SI','ISP Gross SI','HNBU-CN U.S. SI','HNBU-SP U.S. SI','CEBU U.S. SI','ENBU U.S. SI']
    view = st.sidebar.radio('Dashboard',options)
    with st.sidebar.expander('Sales Team validation'):
        st.dataframe(d.groupby(['Sales Team','Team'], dropna=False).agg(Transactions=('Rows','sum'), Amount=('Amount','sum')))
    x = d.copy()
    if view in options[1:5]: x = x[x.Team.eq(view.split()[0].upper())]
    elif view in options[5:7]: x = x[norm(x['Mapped BU']).eq('HNBU') & norm(x['Mapped PLG']).eq(view.split()[0].split('-')[1])]
    elif view in options[7:]: x = x[norm(x['Mapped BU']).eq(view.split()[0])]
    st.subheader(view)
    if x.empty:
        st.warning('No matching records for this category. Check Sales Team validation and selected operating units.')
        st.stop()
else:
    st.title('U.S. SO Dashboard')
    view = st.sidebar.radio('Sales channel', ['DTC POS','DTB POS','AMZ VC POS','AMZ SC POS','Retail POS','ISP POS'])
    try:
        d=load_published((ROOT/'publish_data'/'SO.parquet').read_bytes())
    except Exception as e:
        st.error(f'Published SO data unavailable: {e}')
        st.stop()
    y = int(d.Date.dt.year.max())
    x=d[d.Team.eq(view.removesuffix(' POS'))].copy()
    current=x[x.Date.dt.year.eq(y)]
    if current.empty:
        st.warning('No current-year records for this team.')
        st.stop()
    latest_report = current.ReportEnd.max()
    cutoff = latest_report.date() if pd.notna(latest_report) else None
    seen=set(x.Date.dt.to_period('M'))
    st.caption(f'Data as of: {cutoff:%m/%d/%Y} | Latest Invoice Date for selected team' if cutoff is not None else (f'Latest available month: {current.Date.max():%B %Y} | Exact invoice date unavailable' if view == 'ISP POS' else 'Data as of: unavailable — no valid reporting dates for this team'))
    st.subheader(view+' Trend')
if mode == "SI": y = cutoff.year
months=list(calendar.month_abbr)[1:]
fig=make_subplots(specs=[[{'secondary_y':True}]])
monthly={}
for yr in [y-1,y]:
    g=x[x.Date.dt.year.eq(yr)].groupby(x.Date.dt.month)[['Quantity','Amount']].sum().reindex(range(1,13),fill_value=0).astype(float)
    g.loc[[i for i in g.index if pd.Period(year=yr,month=i,freq='M') not in seen],:]=float('nan')
    if mode=='SI' and yr==y: g.loc[g.index>cutoff.month,:]=float('nan')
    if not d.Date.dt.year.eq(yr).any(): g[:]=float('nan')
    monthly[yr]=g
    fig.add_trace(go.Bar(x=months,y=g.Quantity/1000,name=f'{yr} Units',marker_color='#5596d1' if yr==y else '#ffc000',zorder=0),secondary_y=False)
for yr,g in monthly.items():
    fig.add_trace(go.Scatter(x=months,y=g.Amount/1e6,name=f'{yr} {sales_label}',mode='lines+markers',line=dict(color='#397fc2' if yr==y else '#ed812c',width=3),marker=dict(symbol='triangle-up' if yr==y else 'circle'),connectgaps=False,zorder=10),secondary_y=True)
if mode in ("SI", "SO"):
    # Separate comparison month preferences for SI and SO; shared across categories.
    state_key = f"{mode.lower()}_comparison_month"
    widget_key = f"{mode.lower()}_comparison_widget"
    available = sorted(d.loc[d.Date.dt.year.eq(y), 'Date'].dt.month.unique().tolist())
    today = datetime.now(ZoneInfo('America/Los_Angeles')).date()
    completed = [m for m in available if (y, m) < (today.year, today.month)]
    if mode == 'SI':
        available = [m for m in available if m <= cutoff.month]
        completed = [m for m in completed if m < cutoff.month or (m == cutoff.month and cutoff.day == calendar.monthrange(y, m)[1])]
    default_month = max(completed or available) if available else None
    saved = st.session_state.get(state_key, default_month)
    if saved not in available:
        saved = default_month
    def save_comparison_month():
        st.session_state[state_key] = st.session_state[widget_key]
    latest_month = st.selectbox('YoY Comparison Month', available,
        index=available.index(saved) if saved in available else None, format_func=lambda m: f'{calendar.month_name[m]} {y}',
        key=widget_key, on_change=save_comparison_month)
    st.session_state[state_key] = latest_month
    if latest_month is not None:
        quarter_start = ((latest_month - 1) // 3) * 3 + 1
        def yoy_card(start, end):
            a = monthly[y].Amount.loc[start:end]
            b = monthly[y-1].Amount.loc[start:end]
            if a.isna().any() or b.isna().any() or b.sum() == 0:
                return 'N/A', None
            growth = (a.sum() / b.sum() - 1) * 100
            return f'{growth:+.1f}%', growth
        cards = st.columns(3)
        for card, label, start in zip(cards, ['Month YoY', 'QTD YoY', 'YTD YoY'], [latest_month, quarter_start, 1]):
            value, growth = yoy_card(start, latest_month)
            color = '#16803c' if growth is not None and growth > 0 else '#c62828' if growth is not None and growth < 0 else 'inherit'
            period = months[start-1] if start == latest_month else f'{months[start-1]}–{months[latest_month-1]}'
            card.markdown(f'<div style="font-size:0.9rem">{label}</div><div style="font-size:1.8rem;font-weight:600;color:{color}">{value}</div>', unsafe_allow_html=True)
            card.caption(f'{period} {y} vs {y-1}')
        st.caption('Revenue YoY | Through selected comparison month. Incomplete months may be partial; prior-year comparison uses full calendar months.')
    else:
        for card, label in zip(st.columns(3), ['Month YoY', 'QTD YoY', 'YTD YoY']):
            card.metric(label, 'N/A')
fig.update_layout(barmode='group',height=650,uniformtext=dict(minsize=10,mode='show'),legend=dict(orientation='h',y=-.18),margin=dict(t=40,b=80),hovermode='x unified')
fig.update_yaxes(title_text='Sales revenue (M USD)',secondary_y=True, side='left', rangemode='tozero')
fig.update_yaxes(title_text='Quantity (K pcs)',secondary_y=False,side='right',showgrid=False,rangemode='tozero')
for axis, column, scale, label in [('yaxis2','Amount',1e6,'Revenue axis maximum (M USD)'),('yaxis','Quantity',1000,'Quantity axis maximum (K pcs)')]:
    peak = max([float(g[column].max()) for g in monthly.values() if g[column].notna().any()] or [0]) / scale
    default = max(1.0, round(peak*1.15, 2))
    upper = st.sidebar.number_input(label, min_value=0.01, value=default, key=f'{view}_{axis}')
    fig.layout[axis].update(range=[0,upper], autorange=False)
# Leader lines anchor each draggable label to its original data point.
for trace in fig.data:
    trace.x = list(range(12))
fig.update_xaxes(tickmode='array', tickvals=list(range(12)), ticktext=months)
for yr,g in monthly.items():
    for i, (qty, amount) in enumerate(zip(g.Quantity, g.Amount)):
        if pd.notna(qty):
            fig.add_annotation(x=i + (-0.2 if yr==y-1 else 0.2),
                y=qty/1000, xref='x', yref='y',
                ax=0, ay=-13, axref='pixel', ayref='pixel',
                text=f'{qty/1000:,.2f}' if abs(qty/1000) < 10 else f'{qty/1000:,.0f}', showarrow=True,
                arrowhead=0, arrowwidth=1, arrowcolor='rgba(0,0,0,0)',
                standoff=2, font=dict(size=11))
        if pd.notna(amount):
            fig.add_annotation(x=i, y=amount/1e6, xref='x', yref='y2',
                ax=0, ay=-15 if yr==y else 15, axref='pixel', ayref='pixel',
                text=f'{amount/1e6:,.2f}', showarrow=True,
                arrowhead=0, arrowwidth=1, arrowcolor='rgba(0,0,0,0)',
                standoff=2, font=dict(size=11))
edit_labels = st.checkbox('Enable dragging data labels', value=True)
threshold = st.sidebar.slider('Leader line distance (pixels)', 5, 80, 25, 5)
# Keep showarrow=True so Plotly retains the draggable annotation tail.
# Only the arrow color changes; the anchor and label remain independent.
origins = [[a.ax, a.ay] for a in fig.layout.annotations]
script = r"""
const gd = document.getElementById('{plot_id}');
const origins = ORIGINS;
const threshold = THRESHOLD;
function updateLeaderLines(event) {
    if (event && !Object.keys(event).some(k =>
        /^annotations\[\d+\]\.(ax|ay)$/.test(k) || k === 'annotations' ||
        /^annotations\[\d+\]$/.test(k))) return;
    const changes = {};
    (gd.layout.annotations || []).forEach((a, i) => {
        if (!origins[i]) return;
        const distance = Math.hypot(a.ax - origins[i][0], a.ay - origins[i][1]);
        const color = distance >= threshold ? '#999999' : 'rgba(0,0,0,0)';
        if (a.arrowcolor !== color) changes[`annotations[${i}].arrowcolor`] = color;
    });
    if (Object.keys(changes).length) Plotly.relayout(gd, changes);
}
gd.on('plotly_relayout', updateLeaderLines);
gd.on('plotly_relayout', function(event) {
    const changes = {};
    for (const axis of ['yaxis','yaxis2']) {
        if (Object.keys(event).some(k => k.startsWith(axis + '.range') || k === axis + '.autorange')) {
            const range = gd._fullLayout[axis].range;
            const upper = Math.max(0.01, range[1]);
            if (range[0] !== 0 || range[1] !== upper || gd.layout[axis].autorange) {
                changes[axis + '.range'] = [0, upper];
                changes[axis + '.autorange'] = false;
            }
        }
    }
    if (Object.keys(changes).length) Plotly.relayout(gd, changes);
});
""".replace('ORIGINS', json.dumps(origins)).replace('THRESHOLD', str(threshold))
html = fig.to_html(full_html=True, include_plotlyjs=True, post_script=script,
    config={'editable': False, 'edits': {'annotationPosition': edit_labels,
        'annotationTail': edit_labels}, 'displaylogo': False, 'responsive': True})
components.html(html, height=670, scrolling=False)
st.caption('Drag individual numbers. Leader lines appear after the selected distance and disappear when moved back. Positions may reset on refresh or category changes.')
st.caption('Monthly chart compares full prior-year months with current-year actuals; current month may be partial.')
table=pd.DataFrame({f'{yr} Units':g.Quantity.values for yr,g in monthly.items()},index=months)
for yr,g in monthly.items(): table[f'{yr} {sales_label} (USD)']=g.Amount.values
st.dataframe(table,use_container_width=True)
if mode=='SI':
    st.subheader('Model breakdown')
    st.dataframe(x[x.Date.dt.year.eq(y)].groupby(['Model','Team'],dropna=False)[['Quantity','Amount']].sum().sort_values('Amount',ascending=False),use_container_width=True)
    with st.expander('Mapping validation — all selected operating units'):
        u=d[norm(d['Mapped BU']).eq('') | norm(d['Mapped PLG']).eq('')]
        st.write(f'{u.Rows.sum():,} unmapped rows | ${u.Amount.sum():,.2f} gross SI')
        st.dataframe(u.groupby(['Model','Team'])[['Quantity','Amount']].sum().sort_values('Amount',ascending=False))
