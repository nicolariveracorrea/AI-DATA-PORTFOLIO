package com.portfolio.titan.domain;

public enum OutboxStatus {
    PENDING,
    SENDING,
    PUBLISHED,
    FAILED
}
