/**
 * 智能报价 - API 集成（UI 参考 tmp/智能报价/default.html）
 */
(function () {
    'use strict';

    requireLogin();

    const $ = (sel, root = document) => root.querySelector(sel);
    const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

    const bomTableBody = $('#bomTableBody');
    const bomEmpty = $('#bomEmpty');
    const bomContent = $('#bomContent');
    const batchInput = $('#batchInput');
    const uploadDialog = $('#uploadDialog');
    const fileInput = $('#fileInput');
    const fileInfo = $('#fileInfo');
    const uploadActions = $('#uploadActions');
    const uploadZone = $('#uploadZone');
    const historyDialog = $('#historyDialog');
    const historyTableBody = $('#historyTableBody');
    const historySearchInput = $('#historySearchInput');
    const detailDialog = $('#detailDialog');
    const deleteDialog = $('#deleteDialog');
    const costReportDialog = $('#costReportDialog');
    const quoteReportDialog = $('#quoteReportDialog');

    let currentBomItems = [];
    let lastCalculation = null;
    let currentQuotationId = null;
    let currentSeriesCode = '';
    let currentSeriesName = '';
    let quotationProductName = '未命名产品';
    let quoteSaved = false;
    let currentReportType = null;
    let historyRecords = [];
    let deletingRecordId = null;
    let recalculateTimer = null;
    let recalculateReqId = 0;
  const RECALC_DEBOUNCE_MS = 150;

    const fmtMoney = (n) => '¥' + (Number(n) || 0).toFixed(2);
    const fmtPct = (rate) => ((Number(rate) || 0) * 100).toFixed(1) + '%';
    const stripExt = (name) => (name || '').replace(/\.(txt|csv|xlsx|xls)$/i, '').trim();

    function goHome() {
        window.location.href = '/common/index.html';
    }
    window.goHome = goHome;

    function resetQuoteSavedState() {
        quoteSaved = false;
        currentQuotationId = null;
        const costBtn = $('#generateCost');
        const quoteBtn = $('#generateQuote');
        if (costBtn) {
            costBtn.disabled = true;
            costBtn.style.opacity = '0.6';
            costBtn.title = '请先保存报价';
        }
        if (quoteBtn) {
            quoteBtn.disabled = true;
            quoteBtn.style.opacity = '0.6';
            quoteBtn.title = '请先保存报价';
        }
    }

    function setQuoteSavedState(id, quotationNo) {
        quoteSaved = true;
        currentQuotationId = id;
        const costBtn = $('#generateCost');
        const quoteBtn = $('#generateQuote');
        if (costBtn) {
            costBtn.disabled = false;
            costBtn.style.opacity = '1';
            costBtn.removeAttribute('title');
        }
        if (quoteBtn) {
            quoteBtn.disabled = false;
            quoteBtn.style.opacity = '1';
            quoteBtn.removeAttribute('title');
        }
        showToast(`报价已保存，单号：${quotationNo}`, 'success');
    }

    function resetRates() {
        ['lossRateValue', 'manufactureRateValue', 'managementRateValue', 'profitRateValue', 'taxRateValue'].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.textContent = '—';
        });
    }

    function applyRatesDisplay(rate) {
        if (!rate) {
            resetRates();
            return;
        }
        $('#lossRateValue').textContent = fmtPct(rate.waste_rate);
        $('#manufactureRateValue').textContent = fmtPct(rate.manufacture_rate);
        $('#managementRateValue').textContent = fmtPct(rate.management_rate);
        $('#profitRateValue').textContent = fmtPct(rate.profit_margin);
        $('#taxRateValue').textContent = fmtPct(rate.tax_rate);
    }

    async function loadSeriesRates(seriesCode) {
        if (!seriesCode) {
            resetRates();
            return;
        }
        try {
            const resp = await fetch(`${getApiUrl('quotation', 'seriesRates')}/${encodeURIComponent(seriesCode)}`, {
                headers: authHeaders(),
            });
            const data = await resp.json();
            assertApiOk(resp, data, '加载费率失败');
            applyRatesDisplay(data.data);
        } catch (e) {
            console.warn(e);
            resetRates();
        }
    }

    function renderBomTable(items) {
        bomTableBody.innerHTML = '';
        let materialTotal = 0;
        (items || []).forEach((mat) => {
            const qty = Number(mat.quantity) || 0;
            const price = Number(mat.unit_price) || 0;
            const subtotal = mat.subtotal != null ? Number(mat.subtotal) : qty * price;
            materialTotal += subtotal;
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><span class="material-name">${escapeHtml(mat.name || mat.item_name || '-')}</span></td>
                <td><span class="material-spec">${escapeHtml(mat.spec || '-')}</span></td>
                <td class="text-center">${escapeHtml(mat.unit || '-')}</td>
                <td class="text-right">${qty.toFixed(2)}</td>
                <td class="text-right price">${fmtMoney(price)}</td>
                <td class="text-right subtotal">${fmtMoney(subtotal)}</td>`;
            bomTableBody.appendChild(tr);
        });
        $('#totalMaterialCost').textContent = fmtMoney(materialTotal);
    }

    function escapeHtml(s) {
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function showBomContent() {
        bomEmpty.classList.add('hidden');
        bomContent.classList.remove('hidden');
        $('#rateSection')?.classList.remove('hidden');
    }

    function showEmpty() {
        bomEmpty.classList.remove('hidden');
        bomContent.classList.add('hidden');
        currentBomItems = [];
        lastCalculation = null;
        bomTableBody.innerHTML = '';
        resetSummary();
        resetQuoteSavedState();
    }

    function resetSummary() {
        $('#sumMaterialCost').textContent = fmtMoney(0);
        $('#sumLossCost').textContent = fmtMoney(0);
        $('#sumManufactureCost').textContent = fmtMoney(0);
        $('#sumManagementCost').textContent = fmtMoney(0);
        $('#sumTotalCost').textContent = fmtMoney(0);
        $('#sumProfit').textContent = fmtMoney(0);
        $('#sumTax').textContent = fmtMoney(0);
        $('#sumUnitPrice').textContent = fmtMoney(0);
        $('#sumTotalPrice').textContent = fmtMoney(0);
        $('#totalMaterialCost').textContent = fmtMoney(0);
    }

    function displaySummary(data) {
        if (!data) return;
        $('#sumMaterialCost').textContent = fmtMoney(data.material_cost);
        $('#sumLossCost').textContent = fmtMoney(data.waste_cost);
        $('#sumManufactureCost').textContent = fmtMoney(data.manufacture_cost);
        $('#sumManagementCost').textContent = fmtMoney(data.management_cost);
        $('#sumTotalCost').textContent = fmtMoney(data.total_cost);
        $('#sumProfit').textContent = fmtMoney(data.profit?.amount ?? 0);
        $('#sumTax').textContent = fmtMoney(data.tax?.amount ?? 0);
        $('#sumUnitPrice').textContent = fmtMoney(data.unit_price);
        const totalPrice = data.total_amount != null
            ? Number(data.total_amount)
            : (Number(data.unit_price) || 0) * (parseInt(batchInput.value, 10) || 1);
        $('#sumTotalPrice').textContent = fmtMoney(totalPrice);
    }

    function scheduleRecalculate() {
        if (!currentBomItems.length) return;
        clearTimeout(recalculateTimer);
        recalculateTimer = setTimeout(() => {
            recalculateTimer = null;
            recalculate();
        }, RECALC_DEBOUNCE_MS);
    }

    async function recalculate() {
        if (!currentBomItems.length) return;
        if (!currentSeriesCode) {
            showToast('请先选择产品系列', 'error');
            return;
        }
        const myId = ++recalculateReqId;
        const quantity = Math.max(1, parseInt(batchInput.value, 10) || 1);
        const payload = {
            product_name: quotationProductName,
            quantity,
            bom_items: currentBomItems,
            series_code: currentSeriesCode,
        };
        try {
            const resp = await fetch(getApiUrl('quotation', 'calculate'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', ...authHeaders() },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            assertApiOk(resp, data, '计算失败');
            if (myId !== recalculateReqId) return;

            lastCalculation = data.data;
            if (Array.isArray(data.data.bom_items)) {
                currentBomItems = data.data.bom_items;
                renderBomTable(currentBomItems);
            }
            displaySummary(data.data);
            resetQuoteSavedState();
        } catch (e) {
            if (myId !== recalculateReqId) return;
            showToast('计算失败：' + e.message, 'error');
        }
    }

    async function handleFileUpload(file) {
        if (!file) return;
        quotationProductName = stripExt(file.name) || '未命名产品';
        const formData = new FormData();
        formData.append('file', file);
        try {
            const resp = await fetch(getApiUrl('quotation', 'parseBom'), {
                method: 'POST',
                headers: authHeaders(),
                body: formData,
            });
            const data = await resp.json();
            assertApiOk(resp, data, '解析失败');

            currentBomItems = data.data || [];
            showBomContent();
            renderBomTable(currentBomItems);
            uploadDialog.classList.add('hidden');
            resetQuoteSavedState();

            if (currentSeriesCode) {
                await recalculate();
            } else {
                showToast('BOM 已加载，请选择产品系列后自动计算', 'success');
            }
        } catch (e) {
            showToast('BOM 解析失败：' + e.message, 'error');
        }
    }

    async function saveQuote() {
        if (!currentBomItems.length) {
            showToast('请先上传 BOM', 'error');
            return;
        }
        if (!currentSeriesCode) {
            showToast('请先选择产品系列', 'error');
            return;
        }
        if (!lastCalculation) {
            await recalculate();
        }
        if (!lastCalculation) return;

        const quantity = Math.max(1, parseInt(batchInput.value, 10) || 1);
        const payload = {
            customer_name: null,
            product_name: quotationProductName,
            quantity,
            bom_items: currentBomItems,
            series_code: currentSeriesCode,
            calculation_result: lastCalculation,
            notes: `BOM 物料 ${currentBomItems.length} 项`,
            created_by: (typeof getUser === 'function' ? getUser().username : null) || null,
        };
        try {
            const resp = await fetch(getApiUrl('quotation', 'save'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', ...authHeaders() },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            assertApiOk(resp, data, '保存失败');
            setQuoteSavedState(data.quotation_id, data.quotation_no);
        } catch (e) {
            showToast('保存失败：' + e.message, 'error');
        }
    }

    function fillCostReportDialog(reportData, quotation) {
        const series = quotation?.series_name || currentSeriesName || '—';
        const spec = quotation?.product_spec || '—';
        $('#costProductSeries').textContent = series;
        $('#costProductSpec').textContent = spec;
        $('#costVersion').textContent = quotation?.quotation_no || '—';

        const tbody = costReportDialog.querySelector('.cost-lock-section tbody');
        if (tbody && reportData.locked_costs) {
            tbody.innerHTML = '';
            reportData.locked_costs.forEach(([label, amount, ratio]) => {
                const tr = document.createElement('tr');
                tr.innerHTML = `<td><div style="font-weight:800">${escapeHtml(label)}</div></td><td>${escapeHtml(ratio)}</td><td style="font-weight:800">${fmtMoney(amount)}</td>`;
                tbody.appendChild(tr);
            });
        }
        const costBomBody = $('#costBomTableBody');
        if (costBomBody && reportData.bom_details) {
            costBomBody.innerHTML = '';
            reportData.bom_details.forEach((item) => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td class="material-name">${escapeHtml(item['物料名称'] || '')}</td>
                    <td class="material-spec">${escapeHtml(item['规格'] || '')}</td>
                    <td>${escapeHtml(item['单位'] || '')}</td>
                    <td>${item['用量'] ?? ''}</td>
                    <td>${fmtMoney(item['单价'])}</td>
                    <td style="font-weight:800">${fmtMoney(item['小计'])}</td>`;
                costBomBody.appendChild(tr);
            });
        }
    }

    function fillQuoteReportDialog(reportData, quotation) {
        $('#quoteProductSeries').textContent = quotation?.series_name || currentSeriesName || '—';
        $('#quoteProductSpec').textContent = quotation?.product_spec || '—';
        $('#quoteVersion').textContent = quotation?.quotation_no || '—';
        $('#quoteNo').textContent = quotation?.quotation_no || '—';
        const quoteDateEl = $('#quoteDate');
        if (quoteDateEl) {
            quoteDateEl.textContent = quotation?.created_at
                ? new Date(quotation.created_at).toLocaleString('zh-CN')
                : '—';
        }
        $('#quoteCreator').textContent = quotation?.created_by || '—';
        $('#quoteQuantity').textContent = `${quotation?.quantity || batchInput.value} 件`;

        const tbody = $('#quoteReportTableBody');
        if (!tbody) return;
        tbody.innerHTML = '';
        const rows = [];
        if (reportData.cost_details) {
            reportData.cost_details.forEach(([label, value]) => rows.push([label, '—', value]));
        }
        if (reportData.price_composition) {
            reportData.price_composition.forEach(([label, value]) => rows.push([label, '—', value]));
        }
        rows.forEach(([label, rate, amount]) => {
            const tr = document.createElement('tr');
            const isHighlight = label === '含税单价' || label === '批量总价';
            tr.innerHTML = `<td>${escapeHtml(label)}</td><td>${rate}</td><td style="font-weight:800${isHighlight ? ';color:var(--primary-dark)' : ''}">${typeof amount === 'number' ? fmtMoney(amount) : amount}</td>`;
            tbody.appendChild(tr);
        });
        if (reportData.total_price != null) {
            const tr = document.createElement('tr');
            tr.innerHTML = `<td colspan="2" style="text-align:right;font-weight:900">批量总价</td><td style="font-weight:900;color:var(--primary-dark)">${fmtMoney(reportData.total_price)}</td>`;
            tbody.appendChild(tr);
        }
    }

    async function openReport(type) {
        if (!currentQuotationId) {
            showToast('请先保存报价', 'error');
            return;
        }
        currentReportType = type;
        const endpoint = type === 'approval' ? 'generateApprovalReport' : 'generateCostLockReport';
        try {
            const resp = await fetch(`${getApiUrl('quotation', endpoint)}/${currentQuotationId}`, {
                method: 'POST',
                headers: authHeaders(),
            });
            const data = await resp.json();
            assertApiOk(resp, data, '生成失败');

            const qResp = await fetch(`${getApiUrl('quotation', 'getQuotation')}/${currentQuotationId}`, {
                headers: authHeaders(),
            });
            const qData = await qResp.json();
            const quotation = qData.success ? qData.data : null;

            if (type === 'cost_lock') {
                fillCostReportDialog(data.report_data, quotation);
                costReportDialog.classList.remove('hidden');
            } else {
                fillQuoteReportDialog(data.report_data, quotation);
                quoteReportDialog.classList.remove('hidden');
            }
        } catch (e) {
            showToast('生成报表失败：' + e.message, 'error');
        }
    }

    async function exportReport(type) {
        if (!currentQuotationId) return;
        const endpoint = type === 'approval' ? 'exportApproval' : 'exportCostLock';
        const url = `${getApiUrl('quotation', endpoint)}/${currentQuotationId}`;
        try {
            const resp = await fetch(url, { headers: authHeaders() });
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                throw new Error(apiErrorMessage(err.detail, `下载失败(${resp.status})`));
            }
            const blob = await resp.blob();
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = type === 'approval' ? '产品报价表.xlsx' : '产品成本表.xlsx';
            a.click();
            URL.revokeObjectURL(a.href);
            showToast('导出成功', 'success');
        } catch (e) {
            showToast('导出失败：' + e.message, 'error');
        }
    }

    function renderHistoryTable(filter = '') {
        const q = filter.trim().toLowerCase();
        historyTableBody.innerHTML = '';
        const list = historyRecords.filter((r) => {
            if (!q) return true;
            const hay = [r.product_name, r.series_name, r.product_spec, r.quotation_no]
                .filter(Boolean)
                .join(' ')
                .toLowerCase();
            return hay.includes(q);
        });
        if (!list.length) {
            historyTableBody.innerHTML =
                '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:24px;">暂无报价记录</td></tr>';
            return;
        }
        list.forEach((r) => {
            const tr = document.createElement('tr');
            const unitPrice = r.unit_price != null ? r.unit_price : (r.quantity ? (r.total_amount || 0) / r.quantity : 0);
            const time = r.created_at ? new Date(r.created_at).toLocaleDateString('zh-CN') : '—';
            tr.innerHTML = `
                <td><div class="history-series">${escapeHtml(r.product_name || '-')}</div></td>
                <td>${escapeHtml(r.series_name || '—')}</td>
                <td style="font-size:11px;">${escapeHtml(r.product_spec || '—')}</td>
                <td>—</td>
                <td style="font-weight:800;color:var(--primary-dark);">${fmtMoney(unitPrice)}</td>
                <td>${time}</td>
                <td>${escapeHtml(r.created_by || '—')}</td>
                <td>
                    <div class="history-action-cell">
                        <button class="history-text-btn primary" type="button" data-view-id="${r.id}">详情</button>
                        <button class="history-text-btn danger" type="button" data-delete-id="${r.id}">删除</button>
                    </div>
                </td>`;
            historyTableBody.appendChild(tr);
        });
    }

    async function loadHistory() {
        try {
            const resp = await fetch(getApiUrl('quotation', 'list') + '?page=1&page_size=100', { headers: authHeaders() });
            const data = await resp.json();
            assertApiOk(resp, data, '加载失败');
            historyRecords = data.data || [];
            renderHistoryTable(historySearchInput?.value || '');
        } catch (e) {
            showToast('加载历史记录失败：' + e.message, 'error');
        }
    }

    async function showDetail(id) {
        try {
            const resp = await fetch(`${getApiUrl('quotation', 'getQuotation')}/${id}`, { headers: authHeaders() });
            const data = await resp.json();
            assertApiOk(resp, data, '加载失败');
            const r = data.data;
            $('#detailDialogTitle').textContent = `报价详情 - ${r.product_name || ''}`;
            const sub = $('#detailDialog .history-dialog-desc');
            if (sub) {
                sub.innerHTML = `${escapeHtml(r.quotation_no || '')} · ${r.created_at ? new Date(r.created_at).toLocaleString('zh-CN') : ''}`;
            }
            const versionSel = $('#versionSelector');
            if (versionSel) versionSel.style.display = 'none';

            const sections = detailDialog.querySelectorAll('.detail-section');
            if (sections[0]) {
                const tbody = sections[0].querySelector('tbody');
                const tfoot = sections[0].querySelector('tfoot td:last-child');
                tbody.innerHTML = '';
                let total = 0;
                (r.bom_items || r.bom_config || []).forEach((item) => {
                    const subtotal = Number(item.subtotal) || Number(item.quantity) * Number(item.unit_price) || 0;
                    total += subtotal;
                    const tr = document.createElement('tr');
                    tr.innerHTML = `
                        <td class="material-name">${escapeHtml(item.name || item.item_name || '-')}</td>
                        <td class="material-spec">${escapeHtml(item.spec || '-')}</td>
                        <td>${escapeHtml(item.unit || '-')}</td>
                        <td>${Number(item.quantity || 0).toFixed(2)}</td>
                        <td>${fmtMoney(item.unit_price)}</td>
                        <td style="font-weight:800">${fmtMoney(subtotal)}</td>`;
                    tbody.appendChild(tr);
                });
                if (tfoot) tfoot.textContent = fmtMoney(r.material_cost ?? total);
            }
            if (sections[1]) {
                const tbody = sections[1].querySelector('tbody');
                const tfoot = sections[1].querySelectorAll('tfoot tr');
                tbody.innerHTML = '';
                const rows = [
                    ['材料总成本', '—', r.material_cost],
                    ['损耗成本', fmtPct(r.waste_rate), r.waste_cost],
                    ['制造成本', fmtPct(r.manufacture_rate), r.manufacture_cost],
                    ['管理成本', fmtPct(r.management_rate), r.management_cost],
                    ['利润', fmtPct(r.profit_margin), r.profit_amount],
                    ['税额', fmtPct(r.tax_rate), r.tax_amount],
                ];
                rows.forEach(([label, rate, amount]) => {
                    const tr = document.createElement('tr');
                    tr.innerHTML = `<td>${label}</td><td>${rate}</td><td style="font-weight:800">${fmtMoney(amount)}</td>`;
                    tbody.appendChild(tr);
                });
                if (tfoot[0]) tfoot[0].querySelector('td:last-child').textContent = fmtMoney(r.unit_price);
                if (tfoot[1]) {
                    const batchTotal = (r.unit_price || 0) * (r.quantity || 1);
                    tfoot[1].querySelector('td:last-child').textContent =
                        `${fmtMoney(batchTotal)} (${r.quantity || 1}件)`;
                }
            }
            detailDialog.classList.remove('hidden');
        } catch (e) {
            showToast('加载详情失败：' + e.message, 'error');
        }
    }

    async function confirmDelete() {
        if (!deletingRecordId) return;
        try {
            const resp = await fetch(`${getApiUrl('quotation', 'deleteQuotation')}/${deletingRecordId}`, {
                method: 'DELETE',
                headers: authHeaders(),
            });
            const data = await resp.json();
            assertApiOk(resp, data, '删除失败');
            deleteDialog.classList.add('hidden');
            deletingRecordId = null;
            showToast('报价记录已删除', 'success');
            await loadHistory();
        } catch (e) {
            showToast('删除失败：' + e.message, 'error');
        }
    }

    function closeAllPanels() {
        $$('.custom-select-panel').forEach((p) => p.classList.remove('open'));
        $$('.custom-select-trigger').forEach((t) => t.classList.remove('open'));
        $$('.custom-select').forEach((s) => s.classList.remove('open'));
    }

    async function loadProductSeries() {
        const list = document.querySelector('[data-select="series"] [data-list]');
        if (!list) return;
        list.innerHTML = '';
        try {
            const resp = await fetch(getApiUrl('quotation', 'productSeries'), { headers: authHeaders() });
            const data = await resp.json();
            assertApiOk(resp, data, '加载失败');
            (data.data || []).forEach((s) => {
                const item = document.createElement('div');
                item.className = 'custom-select-item';
                item.dataset.value = s.series_code;
                item.textContent = s.series_name || s.series_code;
                list.appendChild(item);
            });
        } catch (e) {
            showToast('加载产品系列失败：' + e.message, 'error');
        }
    }

    function initCustomSelects() {
        $$('[data-select]').forEach((selectEl) => {
            const type = selectEl.dataset.select;
            const trigger = selectEl.querySelector('[data-trigger]');
            const panel = selectEl.querySelector('[data-panel]');
            const list = selectEl.querySelector('[data-list]');
            const searchInput = selectEl.querySelector('[data-search]');

            if (type === 'spec' || type === 'version') {
                selectEl.classList.add('filter-disabled');
                return;
            }

            trigger.addEventListener('click', (e) => {
                e.stopPropagation();
                const isOpen = panel.classList.contains('open');
                closeAllPanels();
                if (!isOpen) {
                    panel.classList.add('open');
                    trigger.classList.add('open');
                    selectEl.classList.add('open');
                    searchInput?.focus();
                }
            });

            searchInput?.addEventListener('input', () => {
                const keyword = searchInput.value.toLowerCase();
                list.querySelectorAll('.custom-select-item').forEach((item) => {
                    item.classList.toggle('hidden', !item.textContent.toLowerCase().includes(keyword));
                });
            });

            list.addEventListener('click', async (e) => {
                const item = e.target.closest('.custom-select-item');
                if (!item) return;
                const value = item.dataset.value;
                list.querySelectorAll('.custom-select-item').forEach((i) => i.classList.remove('selected'));
                item.classList.add('selected');
                const triggerSpan = trigger.querySelector('span:not(.arrow)');
                triggerSpan.textContent = item.textContent.trim();
                triggerSpan.classList.remove('placeholder');
                closeAllPanels();

                if (type === 'series') {
                    currentSeriesCode = value;
                    currentSeriesName = item.textContent.trim();
                    await loadSeriesRates(value);
                    resetQuoteSavedState();
                    if (currentBomItems.length) await recalculate();
                }
            });
        });

        document.addEventListener('click', (e) => {
            if (!e.target.closest('.custom-select')) closeAllPanels();
        });
    }

    function bindEvents() {
        $$('[data-history-open]').forEach((btn) => {
            btn.addEventListener('click', async () => {
                historyDialog.classList.remove('hidden');
                await loadHistory();
            });
        });
        $$('[data-history-close]').forEach((btn) => btn.addEventListener('click', () => historyDialog.classList.add('hidden')));

        historySearchInput?.addEventListener('input', (e) => renderHistoryTable(e.target.value));

        historyTableBody?.addEventListener('click', (e) => {
            const viewBtn = e.target.closest('[data-view-id]');
            const delBtn = e.target.closest('[data-delete-id]');
            if (viewBtn) showDetail(Number(viewBtn.dataset.viewId));
            if (delBtn) {
                deletingRecordId = Number(delBtn.dataset.deleteId);
                const rec = historyRecords.find((x) => x.id === deletingRecordId);
                $('#deleteDialogMessage').textContent = `确定要删除「${rec?.product_name || '该条'}」这条报价记录吗？删除后无法恢复。`;
                deleteDialog.classList.remove('hidden');
            }
        });

        $$('[data-detail-close]').forEach((btn) => btn.addEventListener('click', () => detailDialog.classList.add('hidden')));
        $$('[data-delete-close]').forEach((btn) => btn.addEventListener('click', () => deleteDialog.classList.add('hidden')));
        $('#confirmDeleteBtn')?.addEventListener('click', confirmDelete);

        $('#openUploadFromEmpty')?.addEventListener('click', () => uploadDialog.classList.remove('hidden'));
        $('#openUploadFromBom')?.addEventListener('click', () => uploadDialog.classList.remove('hidden'));
        $$('[data-upload-close]').forEach((btn) => btn.addEventListener('click', () => uploadDialog.classList.add('hidden')));

        uploadZone?.addEventListener('click', () => fileInput.click());
        uploadZone?.addEventListener('dragover', (e) => {
            e.preventDefault();
            uploadZone.classList.add('drag-over');
        });
        uploadZone.addEventListener('dragleave', () => uploadZone.classList.remove('drag-over'));
        uploadZone.addEventListener('drop', (e) => {
            e.preventDefault();
            uploadZone.classList.remove('drag-over');
            if (e.dataTransfer.files.length) handleFileUpload(e.dataTransfer.files[0]);
        });

        fileInput?.addEventListener('change', (e) => {
            const file = e.target.files[0];
            if (!file) return;
            $('#fileName').textContent = file.name;
            $('#fileSize').textContent = (file.size / 1024).toFixed(1) + ' KB';
            fileInfo.classList.remove('hidden');
            uploadActions.classList.remove('hidden');
            uploadZone.classList.add('hidden');
        });

        $('#fileRemove')?.addEventListener('click', () => {
            fileInfo.classList.add('hidden');
            uploadActions.classList.add('hidden');
            uploadZone.classList.remove('hidden');
            fileInput.value = '';
        });

        $('#startQuote')?.addEventListener('click', () => {
            const file = fileInput.files[0];
            if (file) handleFileUpload(file);
        });

        batchInput?.addEventListener('input', () => scheduleRecalculate());
        $('#saveQuote')?.addEventListener('click', saveQuote);
        $('#generateCost')?.addEventListener('click', () => openReport('cost_lock'));
        $('#generateQuote')?.addEventListener('click', () => openReport('approval'));
        $$('[data-cost-close]').forEach((btn) => btn.addEventListener('click', () => costReportDialog.classList.add('hidden')));
        $$('[data-quote-close]').forEach((btn) => btn.addEventListener('click', () => quoteReportDialog.classList.add('hidden')));
        $('#exportCostReport')?.addEventListener('click', () => exportReport('cost_lock'));
        $('#exportQuoteReport')?.addEventListener('click', () => exportReport('approval'));

        const ghostBtn = $('.topbar .btn.ghost');
        if (ghostBtn && !ghostBtn.dataset.historyOpen) {
            ghostBtn.addEventListener('click', goHome);
        }
    }

    async function bootstrap() {
        const emptyDesc = $('#bomEmpty .empty-desc');
        if (emptyDesc) {
            emptyDesc.textContent =
                '请选择产品系列并上传 BOM 文件；产品型号与 BOM 库加载功能暂未开放。';
        }
        const specTrigger = document.querySelector('[data-select="spec"] [data-trigger] span:not(.arrow)');
        const verTrigger = document.querySelector('[data-select="version"] [data-trigger] span:not(.arrow)');
        if (specTrigger) {
            specTrigger.textContent = '暂未开放';
            specTrigger.classList.add('placeholder');
        }
        if (verTrigger) {
            verTrigger.textContent = '暂未开放';
            verTrigger.classList.add('placeholder');
        }

        initCustomSelects();
        bindEvents();
        await loadProductSeries();
        showEmpty();
        resetQuoteSavedState();
        if (batchInput) batchInput.value = '100';
    }

    bootstrap();
})();
