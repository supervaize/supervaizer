/**
 * WorkbenchForm — follows a job on the workbench page: monitor, console and scheduled steps.
 */
class WorkbenchForm {
    constructor(config) {
        this.agentSlug = config.agentSlug;
        this.monitorUrl = config.monitorUrl || `/manage/agents/${config.agentSlug}/workbench/jobs/`;
        this.monitorContainerId = config.monitorContainerId || 'monitor-container';
        this.errorsContainerId = config.errorsContainerId || 'workbench-errors';
        this.basePath = `/manage/agents/${config.agentSlug}/workbench`;
        this.activeJobId = null;
        // No API key: every call targets /manage, which Tailscale gates.
        this._ws = null;
    }

    async executeStepNow(caseId, stepIndex) {
        if (!this.activeJobId) return;
        try {
            const response = await fetch(
                `${this.basePath}/jobs/${this.activeJobId}/steps/${caseId}/${stepIndex}/execute`,
                { method: 'POST' },
            );
            const result = await response.json();
            if (!response.ok) {
                this.onError(result.detail || 'Execute failed');
            } else {
                this.onError('');
                this.refreshMonitor();
            }
        } catch (e) {
            this.onError(`Network error: ${e.message}`);
        }
    }

    async cancelStep(caseId, stepIndex) {
        if (!this.activeJobId) return;
        try {
            const response = await fetch(
                `${this.basePath}/jobs/${this.activeJobId}/steps/${caseId}/${stepIndex}/cancel`,
                { method: 'POST' },
            );
            if (!response.ok) {
                this.onError('Cancel failed');
            } else {
                this.onError('');
                this.refreshMonitor();
            }
        } catch (e) {
            this.onError(`Network error: ${e.message}`);
        }
    }

    /** Show the Status button. */
    _updateButtons() {
        const status = document.getElementById('btn-status');
        if (status) status.classList.remove('hidden');
    }

    /** Fetch and render the monitor partial for the active job. */
    refreshMonitor() {
        if (!this.activeJobId) return;
        const container = document.getElementById(this.monitorContainerId);
        if (!container) return;
        const url = `${this.basePath}/jobs/${this.activeJobId}`;
        const self = this;
        fetch(url)
            .then(r => r.text())
            .then(html => {
                container.innerHTML = html;
                if (typeof Alpine !== 'undefined') {
                    Alpine.initTree(container);
                }
                // Disconnect WebSocket when job reaches terminal state
                const partial = container.querySelector('#workbench-monitor-partial');
                if (partial && partial.dataset.jobTerminal === 'true') {
                    self.disconnectWebSocket();
                    self._updateButtons();
                }
            })
            .catch(() => {});
    }

    /** Check if the monitor shows a terminal job state. */
    _isJobTerminal() {
        var container = document.getElementById(this.monitorContainerId);
        if (!container) return false;
        var partial = container.querySelector('#workbench-monitor-partial');
        return partial && partial.dataset.jobTerminal === 'true';
    }

    /** Connect a WebSocket that pushes typed signals when state changes. */
    connectWebSocket(jobId) {
        // Don't connect for terminal jobs
        if (this._isJobTerminal()) return;
        this.disconnectWebSocket();
        const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${location.host}${this.basePath}/jobs/${jobId}/ws`;
        this._ws = new WebSocket(wsUrl);
        const self = this;
        this._ws.onmessage = (event) => {
            const msg = event.data;
            if (msg === 'terminal') {
                self.refreshMonitor();
                self._refreshConsole();
                self._refreshJobsList();
                self.disconnectWebSocket();
                self._updateButtons();
            } else if (msg === 'monitor' || msg === 'refresh') {
                self.refreshMonitor();
            } else if (msg === 'console') {
                self._refreshConsole();
            } else if (msg === 'jobs') {
                self._refreshJobsList();
            } else if (msg === 'ping') {
                self._ws.send('pong');
            }
        };
        this._ws.onclose = () => {
            // Only reconnect if job is still active and we didn't intentionally disconnect
            if (self.activeJobId && self._ws && !self._isJobTerminal()) {
                self._ws = null;
                setTimeout(() => {
                    if (self.activeJobId && !self._isJobTerminal()) {
                        self.connectWebSocket(jobId);
                    }
                }, 3000);
            }
        };
        this._ws.onerror = () => {};
    }

    /** Fetch and swap console log entries. */
    _refreshConsole() {
        var el = document.getElementById('console-log-container');
        if (!el) return;
        var url = el.dataset.url;
        if (!url) return;
        fetch(url).then(r => r.text()).then(html => {
            el.innerHTML = html;
            el.scrollTop = el.scrollHeight;
            if (typeof applyConsoleFilter === 'function') applyConsoleFilter();
        }).catch(() => {});
    }

    /** Fetch and swap job history list. */
    _refreshJobsList() {
        var el = document.getElementById('jobs-list-container');
        if (!el) return;
        var url = el.dataset.url;
        if (!url) return;
        fetch(url).then(r => r.text()).then(html => {
            el.innerHTML = html;
        }).catch(() => {});
    }

    /** Close the WebSocket connection. */
    disconnectWebSocket() {
        if (this._ws) {
            const ws = this._ws;
            this._ws = null;
            ws.close();
        }
    }

    /** Load monitor partial and connect WebSocket for live updates. */
    onJobStarted(result) {
        const container = document.getElementById(this.monitorContainerId);
        if (!container) return;
        this._updateButtons();
        // Initial load
        this.refreshMonitor();
        this._refreshConsole();
        this._refreshJobsList();
        // Connect WebSocket — pushes monitor, console, and jobs updates
        this.connectWebSocket(result.id);
    }

    /** Show error in errors container. Override in template if needed. */
    onError(message) {
        const el = document.getElementById(this.errorsContainerId);
        if (el) {
            if (message) {
                el.classList.remove('hidden');
                const inner = el.querySelector('div');
                if (inner) inner.textContent = message;
            } else {
                el.classList.add('hidden');
                const inner = el.querySelector('div');
                if (inner) inner.textContent = '';
            }
        }
    }
}

if (typeof window !== 'undefined') {
    window.WorkbenchForm = WorkbenchForm;
}
