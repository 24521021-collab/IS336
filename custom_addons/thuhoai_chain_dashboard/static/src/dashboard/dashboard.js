import {
    Component,
    onMounted,
    onPatched,
    onWillStart,
    onWillUnmount,
    useRef,
    useState,
} from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

// Bảng màu phân biệt rõ ràng giữa các chi nhánh (CH1: Xanh dương đậm, CH2: Cam nổi bật, ...)
const BRANCH_PALETTE = [
    { border: "#2563eb", bg: "rgba(37, 99, 235, 0.14)", bar: "#2563eb", barHover: "#1d4ed8" },
    { border: "#ea580c", bg: "rgba(234, 88, 12, 0.14)", bar: "#ea580c", barHover: "#c2410c" },
    { border: "#059669", bg: "rgba(5, 150, 105, 0.14)", bar: "#059669", barHover: "#047857" },
    { border: "#7c3aed", bg: "rgba(124, 58, 237, 0.14)", bar: "#7c3aed", barHover: "#6d28d9" },
    { border: "#db2777", bg: "rgba(219, 39, 119, 0.14)", bar: "#db2777", barHover: "#be185d" },
    { border: "#0891b2", bg: "rgba(8, 145, 178, 0.14)", bar: "#0891b2", barHover: "#0e7490" },
];

// Bảng màu cho biểu đồ tỷ trọng nhóm hàng (5 nhóm chính + mở rộng)
const CATEGORY_COLORS = [
    "#2563eb", // Đồ uống
    "#f97316", // Đồ ăn nhanh
    "#10b981", // Ăn vặt
    "#8b5cf6", // Hàng thiết yếu
    "#ec4899", // Đồ dùng cá nhân/học tập
    "#06b6d4",
    "#eab308",
    "#64748b",
];

const PERIOD_OPTIONS = [
    { key: "today", label: "Hôm nay" },
    { key: "7d", label: "7 ngày qua" },
    { key: "30d", label: "30 ngày qua" },
];

function formatVndNumber(value) {
    const num = Math.round(Number(value || 0));
    return new Intl.NumberFormat("vi-VN").format(num) + " ₫";
}

function formatCompactVnd(value) {
    const num = Number(value || 0);
    const abs = Math.abs(num);
    if (abs >= 1_000_000_000) {
        return (num / 1_000_000_000).toLocaleString("vi-VN", { maximumFractionDigits: 2 }) + " tỷ";
    }
    if (abs >= 1_000_000) {
        return (num / 1_000_000).toLocaleString("vi-VN", { maximumFractionDigits: 1 }) + " tr";
    }
    if (abs >= 1_000) {
        return Math.round(num / 1_000).toLocaleString("vi-VN") + "k";
    }
    return Math.round(num).toLocaleString("vi-VN") + " ₫";
}

function formatQtyNumber(value) {
    const num = Number(value || 0);
    return new Intl.NumberFormat("vi-VN", {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2,
    }).format(num);
}

function truncateLabel(text, maxLen = 28) {
    const str = String(text || "");
    return str.length > maxLen ? str.slice(0, maxLen - 1) + "…" : str;
}

/**
 * Plugin inline cho Chart.js: vẽ trực tiếp nhãn số tiền VNĐ trên đỉnh mỗi cột của Bar Chart.
 */
const barTopValuePlugin = {
    id: "thuhoaiBarTopValuePlugin",
    afterDatasetsDraw(chart) {
        const { ctx } = chart;
        ctx.save();
        chart.data.datasets.forEach((dataset, datasetIdx) => {
            const meta = chart.getDatasetMeta(datasetIdx);
            if (meta.hidden) {
                return;
            }
            meta.data.forEach((barElement, index) => {
                const rawVal = Number(dataset.data[index] || 0);
                const text = formatVndNumber(rawVal);
                ctx.font = "600 12px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
                ctx.fillStyle = "#0f172a";
                ctx.textAlign = "center";
                ctx.textBaseline = "bottom";
                ctx.fillText(text, barElement.x, barElement.y - 6);
            });
        });
        ctx.restore();
    },
};

export class ThuHoaiChainDashboard extends Component {
    static template = "thuhoai_chain_dashboard.ChainDashboard";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");

        this.lineCanvasRef = useRef("lineChartCanvas");
        this.barCanvasRef = useRef("barChartCanvas");
        this.topProductsCanvasRef = useRef("topProductsCanvas");
        this.categoryPieCanvasRef = useRef("categoryPieCanvas");

        this.charts = {
            line: null,
            bar: null,
            topProducts: null,
            categoryPie: null,
        };
        this._requestSeq = 0;
        this._shouldRenderCharts = false;
        this.periodOptions = PERIOD_OPTIONS;

        this.state = useState({
            loading: true,
            errorMessage: "",
            selectedBranch: "all",
            period: "30d",
            topMetric: "revenue", // 'revenue' | 'qty'
            meta: {
                timezone: "Asia/Ho_Chi_Minh",
                date_from_label: "",
                date_to_label: "",
                currency_symbol: "₫",
                pos_order_domain: [],
                can_open_pos_orders: false,
            },
            branches: [],
            kpis: {
                total_revenue: 0,
                total_orders: 0,
                aov: 0,
                inventory_value: 0,
            },
            chartData: {
                daily_trend: { labels: [], full_dates: [], datasets: [] },
                branch_comparison: [],
                top_products: { by_revenue: [], by_qty: [] },
                category_share: [],
            },
            productTable: [],
        });

        onWillStart(async () => {
            await Promise.all([
                loadBundle("web.chartjs_lib"),
                this.fetchDashboardData(),
            ]);
        });

        onMounted(() => {
            this._shouldRenderCharts = false;
            this.renderAllCharts();
        });

        onPatched(() => {
            if (this._shouldRenderCharts) {
                this._shouldRenderCharts = false;
                this.renderAllCharts();
            }
        });

        onWillUnmount(() => {
            this.destroyAllCharts();
        });
    }

    // -------------------------------------------------------------------------
    // Formatters & Computed Getters dùng trong Template OWL
    // -------------------------------------------------------------------------

    formatVnd(value) {
        return formatVndNumber(value);
    }

    formatQty(value) {
        return formatQtyNumber(value);
    }

    formatInt(value) {
        return new Intl.NumberFormat("vi-VN").format(Math.round(Number(value || 0)));
    }

    get selectedBranchLabel() {
        if (this.state.selectedBranch === "all") {
            return "Tất cả chi nhánh";
        }
        const found = this.state.branches.find((b) => b.key === this.state.selectedBranch);
        return found ? found.display_name : "Tất cả chi nhánh";
    }

    get activeTopProducts() {
        const top = this.state.chartData.top_products || { by_revenue: [], by_qty: [] };
        return this.state.topMetric === "qty" ? top.by_qty || [] : top.by_revenue || [];
    }

    get hasTopProducts() {
        return this.activeTopProducts.length > 0;
    }

    get hasCategoryShare() {
        return (this.state.chartData.category_share || []).length > 0;
    }

    get hasBranchComparison() {
        return (this.state.chartData.branch_comparison || []).length > 0;
    }

    get hasDailyTrend() {
        const trend = this.state.chartData.daily_trend;
        return Boolean(trend && trend.labels && trend.labels.length > 0 && trend.datasets.length > 0);
    }

    get tableTotalQty() {
        return (this.state.productTable || []).reduce((acc, row) => acc + Number(row.qty_sold || 0), 0);
    }

    get tableTotalRevenue() {
        return (this.state.productTable || []).reduce((acc, row) => acc + Number(row.revenue || 0), 0);
    }

    getBranchColor(branchKey, fallbackIdx = 0) {
        const idx = this.state.branches.findIndex((b) => b.key === branchKey);
        const paletteIdx = idx >= 0 ? idx : fallbackIdx;
        return BRANCH_PALETTE[paletteIdx % BRANCH_PALETTE.length];
    }

    // -------------------------------------------------------------------------
    // Tương tác Bộ lọc & Điều hướng đối chiếu POS
    // -------------------------------------------------------------------------

    async onSelectBranch(branchKey) {
        if (this.state.selectedBranch === branchKey) {
            return;
        }
        this.state.selectedBranch = branchKey;
        await this.fetchDashboardData();
    }

    async onBranchDropdownChange(ev) {
        await this.onSelectBranch(ev.target.value);
    }

    async onSelectPeriod(periodKey) {
        if (this.state.period === periodKey) {
            return;
        }
        this.state.period = periodKey;
        await this.fetchDashboardData();
    }

    async onRefresh() {
        await this.fetchDashboardData();
    }

    setTopMetric(metric) {
        if (this.state.topMetric === metric) {
            return;
        }
        this.state.topMetric = metric;
        this.renderTopProductsChart();
    }

    openMatchingPosOrders() {
        const domain = this.state.meta.pos_order_domain || [];
        this.actionService.doAction({
            type: "ir.actions.act_window",
            name: `Đơn hàng POS (${this.selectedBranchLabel})`,
            res_model: "pos.order",
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain: domain,
            target: "current",
        });
    }

    // -------------------------------------------------------------------------
    // Gọi RPC tải dữ liệu từ Backend AbstractModel
    // -------------------------------------------------------------------------

    async fetchDashboardData() {
        const seq = ++this._requestSeq;
        this.state.loading = true;
        this.state.errorMessage = "";

        try {
            const data = await this.orm.call(
                "thuhoai.chain.dashboard",
                "get_dashboard_data",
                [],
                {
                    branch_key: this.state.selectedBranch,
                    period: this.state.period,
                }
            );
            if (seq !== this._requestSeq) {
                return;
            }

            this.state.meta = data.meta || this.state.meta;
            this.state.selectedBranch = data.meta?.selected_branch || "all";
            this.state.branches = data.branches || [];
            this.state.kpis = data.kpis || {
                total_revenue: 0,
                total_orders: 0,
                aov: 0,
                inventory_value: 0,
            };
            this.state.chartData = data.charts || {
                daily_trend: { labels: [], full_dates: [], datasets: [] },
                branch_comparison: [],
                top_products: { by_revenue: [], by_qty: [] },
                category_share: [],
            };
            this.state.productTable = data.product_table || [];
            this._shouldRenderCharts = true;
        } catch (err) {
            if (seq !== this._requestSeq) {
                return;
            }
            this.state.errorMessage =
                err?.data?.message || err?.message || "Không thể tải dữ liệu Dashboard Chuỗi.";
        } finally {
            if (seq === this._requestSeq) {
                this.state.loading = false;
            }
        }
    }

    // -------------------------------------------------------------------------
    // Quản lý vòng đời & Vẽ 4 biểu đồ Chart.js
    // -------------------------------------------------------------------------

    destroyChart(key) {
        if (this.charts[key]) {
            this.charts[key].destroy();
            this.charts[key] = null;
        }
    }

    destroyAllCharts() {
        Object.keys(this.charts).forEach((key) => this.destroyChart(key));
    }

    renderAllCharts() {
        if (!window.Chart) {
            return;
        }
        this.renderDailyLineChart();
        this.renderBranchBarChart();
        this.renderTopProductsChart();
        this.renderCategoryPieChart();
    }

    renderDailyLineChart() {
        this.destroyChart("line");
        const canvas = this.lineCanvasRef.el;
        if (!canvas || !this.hasDailyTrend) {
            return;
        }

        const trend = this.state.chartData.daily_trend;
        const singleDay = trend.labels.length <= 1;

        const datasets = trend.datasets.map((ds, idx) => {
            const color = this.getBranchColor(ds.branch_key, idx);
            return {
                label: ds.label,
                data: ds.data,
                borderColor: color.border,
                backgroundColor: color.bg,
                borderWidth: 2.5,
                tension: 0.32,
                fill: true,
                pointRadius: singleDay ? 6 : trend.labels.length <= 7 ? 4 : 2.5,
                pointHoverRadius: 6,
                pointBackgroundColor: color.border,
                pointBorderColor: "#ffffff",
                pointBorderWidth: 1.5,
            };
        });

        this.charts.line = new window.Chart(canvas, {
            type: "line",
            data: {
                labels: trend.labels,
                datasets,
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: "index",
                    intersect: false,
                },
                plugins: {
                    legend: {
                        display: true,
                        position: "top",
                        align: "end",
                        labels: {
                            usePointStyle: true,
                            boxWidth: 8,
                            font: { size: 12, weight: "600" },
                        },
                    },
                    tooltip: {
                        callbacks: {
                            title: (items) => {
                                const idx = items[0]?.dataIndex ?? 0;
                                return `Ngày ${trend.full_dates?.[idx] || trend.labels[idx] || ""}`;
                            },
                            label: (ctx) => ` ${ctx.dataset.label}: ${formatVndNumber(ctx.parsed.y)}`,
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: {
                            maxRotation: 0,
                            autoSkip: true,
                            maxTicksLimit: 10,
                            font: { size: 11 },
                        },
                    },
                    y: {
                        beginAtZero: true,
                        grid: { color: "rgba(148, 163, 184, 0.2)" },
                        ticks: {
                            font: { size: 11 },
                            callback: (val) => formatCompactVnd(val),
                        },
                    },
                },
            },
        });
    }

    renderBranchBarChart() {
        this.destroyChart("bar");
        const canvas = this.barCanvasRef.el;
        if (!canvas || !this.hasBranchComparison) {
            return;
        }

        const items = this.state.chartData.branch_comparison;
        const labels = items.map((b) => b.label);
        const values = items.map((b) => b.revenue);
        const bgColors = items.map((b, i) => this.getBranchColor(b.branch_key, i).bar);
        const hoverColors = items.map((b, i) => this.getBranchColor(b.branch_key, i).barHover);

        this.charts.bar = new window.Chart(canvas, {
            type: "bar",
            data: {
                labels,
                datasets: [
                    {
                        label: "Doanh thu POS",
                        data: values,
                        backgroundColor: bgColors,
                        hoverBackgroundColor: hoverColors,
                        borderRadius: 8,
                        maxBarThickness: 72,
                    },
                ],
            },
            plugins: [barTopValuePlugin],
            options: {
                responsive: true,
                maintainAspectRatio: false,
                layout: {
                    padding: { top: 28, right: 12, left: 8 },
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const branchItem = items[ctx.dataIndex];
                                const ordersText = branchItem ? ` (${branchItem.order_count} đơn)` : "";
                                return ` Doanh thu: ${formatVndNumber(ctx.parsed.y)}${ordersText}`;
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        ticks: {
                            font: { size: 12, weight: "600" },
                        },
                    },
                    y: {
                        beginAtZero: true,
                        grace: "16%",
                        grid: { color: "rgba(148, 163, 184, 0.2)" },
                        ticks: {
                            font: { size: 11 },
                            callback: (val) => formatCompactVnd(val),
                        },
                    },
                },
            },
        });
    }

    renderTopProductsChart() {
        this.destroyChart("topProducts");
        const canvas = this.topProductsCanvasRef.el;
        const products = this.activeTopProducts;
        if (!canvas || !products.length) {
            return;
        }

        const isQty = this.state.topMetric === "qty";
        const labels = products.map((p) => truncateLabel(p.short_name || p.product_name, 30));
        const values = products.map((p) => (isQty ? p.qty_sold : p.revenue));

        this.charts.topProducts = new window.Chart(canvas, {
            type: "bar",
            data: {
                labels,
                datasets: [
                    {
                        label: isQty ? "Số lượng bán" : "Doanh thu",
                        data: values,
                        backgroundColor: isQty ? "rgba(16, 185, 129, 0.85)" : "rgba(37, 99, 235, 0.85)",
                        hoverBackgroundColor: isQty ? "#059669" : "#1d4ed8",
                        borderRadius: 6,
                        barThickness: 18,
                    },
                ],
            },
            options: {
                indexAxis: "y",
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            title: (items) => {
                                const item = products[items[0]?.dataIndex ?? 0];
                                return item ? item.product_name : "";
                            },
                            label: (ctx) => {
                                const item = products[ctx.dataIndex];
                                if (!item) {
                                    return "";
                                }
                                const uom = item.uom_name ? ` ${item.uom_name}` : "";
                                return [
                                    ` Doanh thu: ${formatVndNumber(item.revenue)}`,
                                    ` Số lượng: ${formatQtyNumber(item.qty_sold)}${uom}`,
                                    ` Nhóm hàng: ${item.category_name}`,
                                ];
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        beginAtZero: true,
                        grid: { color: "rgba(148, 163, 184, 0.2)" },
                        ticks: {
                            font: { size: 11 },
                            callback: (val) => (isQty ? formatQtyNumber(val) : formatCompactVnd(val)),
                        },
                    },
                    y: {
                        grid: { display: false },
                        ticks: {
                            font: { size: 11.5 },
                        },
                    },
                },
            },
        });
    }

    renderCategoryPieChart() {
        this.destroyChart("categoryPie");
        const canvas = this.categoryPieCanvasRef.el;
        const categories = this.state.chartData.category_share || [];
        if (!canvas || !categories.length) {
            return;
        }

        const labels = categories.map((c) => `${c.category_name} (${c.share_pct}%)`);
        const values = categories.map((c) => c.revenue);
        const colors = categories.map((_, idx) => CATEGORY_COLORS[idx % CATEGORY_COLORS.length]);

        this.charts.categoryPie = new window.Chart(canvas, {
            type: "doughnut",
            data: {
                labels,
                datasets: [
                    {
                        data: values,
                        backgroundColor: colors,
                        borderColor: "#ffffff",
                        borderWidth: 2,
                        hoverOffset: 6,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "58%",
                plugins: {
                    legend: {
                        display: true,
                        position: "bottom",
                        labels: {
                            usePointStyle: true,
                            padding: 14,
                            font: { size: 12 },
                        },
                    },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const cat = categories[ctx.dataIndex];
                                const pct = cat ? cat.share_pct : 0;
                                return ` ${formatVndNumber(ctx.parsed)} (${pct}%)`;
                            },
                        },
                    },
                },
            },
        });
    }
}

registry.category("actions").add("thuhoai_chain_dashboard", ThuHoaiChainDashboard);
