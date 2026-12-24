// Package aether is a client for the AETHER control plane API. It uses only the standard library.
package aether

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// Error is a refusal or failure, in the control plane's own words.
type Error struct {
	Status  int
	Message string
}

func (e *Error) Error() string { return e.Message }

// Guest is one virtual machine.
type Guest struct {
	ID        string `json:"id"`
	Status    string `json:"status"`
	MemoryMiB int    `json:"memory_mib"`
	CPUs      int    `json:"cpus"`
}

// Client talks to one control plane. The zero HTTP client is http.DefaultClient.
type Client struct {
	URL, Token string
	HTTP       *http.Client
}

// New returns a client for http://127.0.0.1:8787.
func New(token string) *Client { return &Client{URL: "http://127.0.0.1:8787", Token: token} }

// Do sends a request and decodes the answer into out, which may be nil.
func (c *Client) Do(ctx context.Context, method, path string, body, out any) error {
	var data []byte
	if method == http.MethodPost {
		if body == nil {
			body = struct{}{}
		}
		var err error
		if data, err = json.Marshal(body); err != nil {
			return err
		}
	}
	request, err := http.NewRequestWithContext(ctx, method, strings.TrimRight(c.URL, "/")+path, bytes.NewReader(data))
	if err != nil {
		return err
	}
	if c.Token != "" {
		request.Header.Set("Authorization", "Bearer "+c.Token)
	}
	request.Header.Set("Content-Type", "application/json")
	client := c.HTTP
	if client == nil {
		client = http.DefaultClient
	}
	answer, err := client.Do(request)
	if err != nil {
		return err
	}
	defer answer.Body.Close()
	if answer.StatusCode >= 300 {
		var refusal struct{ Error string }
		if json.NewDecoder(answer.Body).Decode(&refusal) != nil || refusal.Error == "" {
			refusal.Error = answer.Status
		}
		return &Error{answer.StatusCode, refusal.Error}
	}
	if out == nil {
		return nil
	}
	return json.NewDecoder(answer.Body).Decode(out)
}

// Guests lists every virtual machine.
func (c *Client) Guests(ctx context.Context) ([]Guest, error) {
	var found struct{ Instances []Guest }
	err := c.Do(ctx, http.MethodGet, "/api/vms", nil, &found)
	return found.Instances, err
}

// Guest runs an action such as start, stop, checkpoint or rewind.
func (c *Client) Guest(ctx context.Context, id, action string, options map[string]any, out any) error {
	if options == nil {
		options = map[string]any{}
	}
	return c.Do(ctx, http.MethodPost, "/api/vms/"+url.PathEscape(id)+"/"+url.PathEscape(action), options, out)
}

// RunJob submits a job, waits for it until ctx ends and decodes its result into out.
func (c *Client) RunJob(ctx context.Context, kind string, payload map[string]any, out any) error {
	if payload == nil {
		payload = map[string]any{}
	}
	var job struct {
		ID, Status, Error string
		Result            json.RawMessage
	}
	if err := c.Do(ctx, http.MethodPost, "/api/jobs", map[string]any{"kind": kind, "payload": payload}, &job); err != nil {
		return err
	}
	path := "/api/jobs/" + job.ID
	for {
		if err := c.Do(ctx, http.MethodGet, path, nil, &job); err != nil {
			return err
		}
		switch job.Status {
		case "completed":
			if out == nil {
				return nil
			}
			return json.Unmarshal(job.Result, out)
		case "failed", "cancelled":
			return &Error{http.StatusConflict, fmt.Sprintf("job %s: %s", job.Status, job.Error)}
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(500 * time.Millisecond):
		}
	}
}
