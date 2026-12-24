package aether

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"
)

func TestAgainstALiveControlPlane(t *testing.T) {
	address := os.Getenv("AETHER_URL")
	if address == "" {
		t.Skip("set AETHER_URL and AETHER_OPERATOR_TOKEN")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	client := &Client{URL: address, Token: os.Getenv("AETHER_OPERATOR_TOKEN")}
	guests, err := client.Guests(ctx)
	if err != nil || len(guests) == 0 || guests[0].ID != "default" {
		t.Fatal(guests, err)
	}
	var result map[string]any
	if err := client.RunJob(ctx, "capacity_estimate", nil, &result); err != nil || len(result) == 0 {
		t.Fatal(result, err)
	}
	var refused *Error
	err = (&Client{URL: address, Token: "wrong"}).Guest(ctx, "default", "stop", nil, nil)
	if !errors.As(err, &refused) || refused.Status != 401 {
		t.Fatal(err)
	}
}
