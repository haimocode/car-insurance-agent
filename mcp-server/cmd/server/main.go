package main

import (
	"encoding/json"
	"log"
	"net/http"
	"time"
)

type toolRequest struct {
	Intent  string            `json:"intent"`
	Payload map[string]string `json:"payload"`
}

type toolResponse struct {
	TraceID string         `json:"traceId"`
	Tool    string         `json:"tool"`
	Result  map[string]any `json:"result"`
}

func main() {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", healthz)
	mux.HandleFunc("/mcp/tools/bind-vehicle", stubTool("bind_vehicle"))
	mux.HandleFunc("/mcp/tools/quote", stubTool("quote"))
	mux.HandleFunc("/mcp/tools/query-policy", stubTool("query_policy"))
	mux.HandleFunc("/mcp/tools/ocr", stubTool("ocr"))
	mux.HandleFunc("/mcp/tools/create-order-link", stubTool("create_order_link"))

	server := &http.Server{
		Addr:              ":8080",
		Handler:           mux,
		ReadHeaderTimeout: 5 * time.Second,
	}

	log.Println("MCP demo server listening on http://localhost:8080")
	log.Fatal(server.ListenAndServe())
}

func healthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func stubTool(tool string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			writeJSON(w, http.StatusMethodNotAllowed, map[string]string{"error": "method not allowed"})
			return
		}

		var req toolRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
			return
		}

		resp := toolResponse{
			TraceID: time.Now().UTC().Format("20060102150405.000000000"),
			Tool:    tool,
			Result: map[string]any{
				"accepted": true,
				"intent":   req.Intent,
				"payload":  req.Payload,
				"next":     "wire real carrier/agent implementation here",
			},
		}
		writeJSON(w, http.StatusOK, resp)
	}
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
