/**
 * API Client for Manufacturing Optimizer
 */

const API_BASE_URL = 'http://127.0.0.1:8000';

export class ApiClient {
    constructor() {
        this.baseUrl = API_BASE_URL;
    }

    async request(endpoint, options = {}) {
        const url = `${this.baseUrl}${endpoint}`;
        const method = String(options.method || 'GET').toUpperCase();
        const isRead = method === 'GET' || method === 'HEAD';
        const heavyWrite = method === 'POST' && (
            endpoint === '/calculate-cpm' ||
            endpoint === '/optimize' ||
            endpoint === '/train' ||
            endpoint.startsWith('/ai/')
        );
        const timeoutMs = Math.max(
            1000,
            Number(options.timeoutMs) || (isRead ? 15000 : heavyWrite ? 120000 : 30000)
        );
        const controller = new AbortController();
        const callerSignal = options.signal;
        let callerAbortHandler = null;
        const timer = setTimeout(() => controller.abort(), timeoutMs);

        if (callerSignal) {
            if (callerSignal.aborted) {
                controller.abort();
            } else {
                callerAbortHandler = () => controller.abort();
                callerSignal.addEventListener('abort', callerAbortHandler, { once: true });
            }
        }

        const requestOptions = { ...options, signal: controller.signal };
        delete requestOptions.timeoutMs;

        try {
            const response = await fetch(url, {
                ...requestOptions,
                headers: {
                    'Content-Type': 'application/json',
                    ...options.headers
                }
            });

            if (!response.ok) {
                let detail = '';
                try {
                    const payload = await response.clone().json();
                    detail = payload.detail || payload.message || '';
                } catch (_) {}
                throw new Error(detail || `HTTP ${response.status} · ${endpoint}`);
            }

            return await response.json();
        } catch (error) {
            if (controller.signal.aborted && !(callerSignal && callerSignal.aborted)) {
                const timeoutError = new Error(`Превышено время ожидания API: ${endpoint} (${Math.round(timeoutMs / 1000)} с)`);
                timeoutError.name = 'TimeoutError';
                console.error(`API Timeout [${endpoint}]:`, timeoutError);
                throw timeoutError;
            }
            console.error(`API Error [${endpoint}]:`, error);
            throw error;
        } finally {
            clearTimeout(timer);
            if (callerSignal && callerAbortHandler) {
                callerSignal.removeEventListener('abort', callerAbortHandler);
            }
        }
    }

    async get(endpoint) {
        return this.request(endpoint, { method: 'GET' });
    }

    async post(endpoint, data) {
        return this.request(endpoint, {
            method: 'POST',
            body: JSON.stringify(data)
        });
    }

    async put(endpoint, data) {
        return this.request(endpoint, {
            method: 'PUT',
            body: JSON.stringify(data)
        });
    }

    async delete(endpoint) {
        return this.request(endpoint, { method: 'DELETE' });
    }

    // Operations
    async getOperations() {
        return this.get('/operations');
    }

    async createOperation(operation) {
        return this.post('/operations', operation);
    }

    async updateOperation(id, operation) {
        return this.put(`/operations/${id}`, operation);
    }

    async deleteOperation(id) {
        return this.delete(`/operations/${id}`);
    }

    // CPM
    async calculateCPM(operations) {
        return this.post('/calculate-cpm', { operations });
    }

    // AI
    async optimize(operations, availableWorkers, targetEfficiency) {
        return this.post('/optimize', {
            operations,
            available_workers: availableWorkers,
            target_efficiency: targetEfficiency
        });
    }

    async predict(data) {
        return this.post('/predict', data);
    }

    async train(trainingData) {
        return this.post('/train', { data: trainingData });
    }

    async getStatistics() {
        return this.get('/statistics');
    }

    // Brigades & Workers
    async getBrigades() {
        return this.get('/brigades');
    }

    async getWorkers() {
        return this.get('/workers');
    }

    async getWorkersByBrigade(brigadeId) {
        return this.get(`/workers/brigade/${brigadeId}`);
    }

    // Health
    async healthCheck() {
        return this.get('/health');
    }
}

export const apiClient = new ApiClient();