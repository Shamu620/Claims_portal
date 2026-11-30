document.addEventListener('DOMContentLoaded', function () {
    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    // ---------- Helpers ----------
    // Read JSON written by Django's json_script; fall back to [] if missing/invalid
    function readJson(id) {
        const el = document.getElementById(id);
        if (!el) return [];
        try {
            return JSON.parse(el.textContent);
        } catch (e) {
            console.error('Could not parse JSON for #' + id, e);
            return [];
        }
    }

    // Decimals arrive as strings from Django, so convert; keep null for missing values
    function toNum(value) {
        if (value === null || value === undefined || value === '') return null;
        const n = Number(value);
        return Number.isNaN(n) ? null : n;
    }

    // Distinct colour per underwriter using evenly spaced hues
    function colorForIndex(i, total) {
        const hue = Math.round((360 / total) * i);
        return `hsl(${hue}, 70%, 45%)`;
    }

    // Shared options so every chart is configured the same way
    function baseOptions({ title, yTitle, tooltipSuffix = '', yTickSuffix = '', yMax }) {
        const yScale = {
            beginAtZero: true,
            title: { display: true, text: yTitle }
        };
        if (yMax !== undefined) yScale.max = yMax;
        if (yTickSuffix) {
            yScale.ticks = { callback: value => value + yTickSuffix };
        }

        const options = {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    display: true,
                    position: 'top',
                    labels: { usePointStyle: true }
                },
                title: { display: true, text: title, font: { size: 16 } }
            },
            scales: {
                x: { title: { display: true, text: 'Month(s)' } },
                y: yScale
            }
        };

        if (tooltipSuffix) {
            options.plugins.tooltip = {
                callbacks: {
                    label: ctx => (ctx.parsed.y === null ? '' : ctx.parsed.y + tooltipSuffix)
                }
            };
        }
        return options;
    }

    // Normalise a month value ("Jan", "January", "jan", 1..12) to the "Jan".."Dec" key.
    function monthKey(value) {
        if (value === null || value === undefined) return null;
        if (typeof value === 'number' && value >= 1 && value <= 12) return MONTHS[value - 1];
        const text = String(value).trim().slice(0, 3).toLowerCase();
        const index = MONTHS.findIndex(m => m.toLowerCase() === text);
        return index === -1 ? null : MONTHS[index];
    }

    // Place each item under its own month BY NAME (never by array position).
    // Months with no data stay null so Chart.js draws a gap instead of a wrong value.
    function byMonth(items, field) {
        const values = {};
        (Array.isArray(items) ? items : []).forEach(item => {
            if (!item) return;
            const key = monthKey(item.month);
            if (key) values[key] = toNum(item[field]);
        });
        return MONTHS.map(m => (m in values ? values[m] : null));
    }

    // Year shown in the chart titles comes from the server (json_script "report-year").
    function readYear() {
        const el = document.getElementById('report-year');
        if (el) {
            try {
                const year = JSON.parse(el.textContent);
                if (year !== null && year !== '') return String(year);
            } catch (e) {
                console.error('Could not parse JSON for #report-year', e);
            }
        }
        return String(new Date().getFullYear());
    }
    const reportYear = readYear();

    // ---------- Data ----------
    const lodgedClosed = readJson('lodged-closed-data');
    const lodgedTrends = byMonth(lodgedClosed, 'lodged');
    const closedTrends = byMonth(lodgedClosed, 'closed');

    const avgTatValues = byMonth(readJson('avg-tat-data'), 'avg_tat');
    const avgSettlementRatioValues = byMonth(readJson('avg-settlement-data'), 'settlement_ratio');

    const settlementData = {};
    const settlementItems = readJson('settlement-data');
    (Array.isArray(settlementItems) ? settlementItems : []).forEach(item => {
        if (!item || item.underwriter === undefined || item.underwriter === null) return;
        // `data` is keyed by month name; normalise keys so "January"/"jan" also work.
        const raw = item.data || {};
        const data = {};
        Object.keys(raw).forEach(k => {
            const key = monthKey(k);
            if (key) data[key] = raw[k];
        });
        settlementData[item.underwriter] = MONTHS.map(m => toNum(data[m]));
    });
    const underwritersList = Object.keys(settlementData);

    // ---------- Chart 1: Lodged vs Closed ----------
    new Chart(document.getElementById('lodged-closed-trend-graph'), {
        type: 'line',
        data: {
            labels: MONTHS,
            datasets: [
                {
                    label: 'Lodged Claims',
                    data: lodgedTrends,
                    fill: '+1',
                    backgroundColor: 'rgba(45, 104, 235, 0.1)',
                    borderColor: '#2563EB',
                    pointRadius: 4,
                    pointBackgroundColor: '#2563EB',
                    tension: 0.3
                },
                {
                    label: 'Closed Claims',
                    data: closedTrends,
                    borderColor: 'orange',
                    pointRadius: 4,
                    pointBackgroundColor: 'orange',
                    tension: 0.3
                }
            ]
        },
        options: baseOptions({
            title: `Lodged vs Closed Claims Trend - ${reportYear}`,
            yTitle: "Claims' Number"
        })
    });

    // ---------- Chart 2: Average turnaround time ----------
    new Chart(document.getElementById('avg-tat-per-month-trend'), {
        type: 'line',
        data: {
            labels: MONTHS,
            datasets: [{
                label: 'Average Turnaround Time',
                data: avgTatValues,
                fill: true,
                backgroundColor: 'rgba(135, 206, 235, 0.3)',
                borderColor: '#2563EB',
                pointRadius: 4,
                pointBackgroundColor: '#2563EB',
                tension: 0.3
            }]
        },
        options: baseOptions({
            title: `Average Turnaround Time Trend - ${reportYear}`,
            yTitle: 'Average Turnaround Time (days)',
            tooltipSuffix: ' days'
        })
    });

    // ---------- Chart 3: Average settlement ratio ----------
    new Chart(document.getElementById('avg-settlement-ratio-per-month-trend-graph'), {
        type: 'line',
        data: {
            labels: MONTHS,
            datasets: [{
                label: 'Average Settlement Ratio',
                data: avgSettlementRatioValues,
                fill: true,
                backgroundColor: 'rgba(53, 122, 84, 0.15)',
                borderColor: '#357A54',
                pointRadius: 4,
                pointBackgroundColor: '#357A54',
                tension: 0.3
            }]
        },
        options: baseOptions({
            title: `Average Settlement Ratio Trend - ${reportYear}`,
            yTitle: 'Average Settlement Ratio (%)',
            tooltipSuffix: ' %',
            yTickSuffix: '%',
            yMax: 100
        })
    });

    // ---------- Chart 4: Settlement ratio per underwriter ----------
    const settlementRatioChart = new Chart(
        document.getElementById('settlement-ratio-trend-for-each-underwriter'),
        {
            type: 'line',
            data: { labels: MONTHS, datasets: [] },
            options: baseOptions({
                title: `Settlement Ratio Trend by Underwriter - ${reportYear}`,
                yTitle: 'Settlement Ratio (%)',
                tooltipSuffix: '%',
                yTickSuffix: '%'
            })
        }
    );

    const underwriterDatasets = underwritersList.map((underwriter, i) => {
        const color = colorForIndex(i, underwritersList.length);
        return {
            label: underwriter,
            data: settlementData[underwriter],
            backgroundColor: 'rgba(45, 104, 235, 0.1)',
            borderColor: color,
            pointRadius: 4,
            pointBackgroundColor: color,
            tension: 0.3,
            fill: true,
            borderWidth: 2,
            spanGaps: true // skip missing months instead of dropping the line to zero
        };
    });

    const underwriterSelect = document.getElementById('underwriter-select');

    underwritersList.forEach(function (underwriter) {
        const option = document.createElement('option');
        option.value = underwriter;
        option.textContent = underwriter;
        underwriterSelect.appendChild(option);
    });

    underwriterSelect.addEventListener('change', function () {
        const selected = underwriterDatasets.find(ds => ds.label === underwriterSelect.value);
        settlementRatioChart.data.datasets = selected ? [selected] : [];
        settlementRatioChart.update();
    });

    // Select the first underwriter by default so the chart isn't empty on load
    if (underwritersList.length > 0) {
        underwriterSelect.value = underwritersList[0];
        underwriterSelect.dispatchEvent(new Event('change'));
    }
});