package com.portfolio.titan.stock;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.core.script.RedisScript;
import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * Redis-backed stock gate.
 *
 * <p>All stock mutations are executed inside Lua scripts so that checking and
 * decrementing the available quantity is a single atomic operation from Redis'
 * point of view. A multi-SKU reservation either reserves every line or none.</p>
 */
@Component
@Profile("!test")
public class RedisStockStore implements StockStore {

    private static final Logger log = LoggerFactory.getLogger(RedisStockStore.class);

    private static final String RESERVE_SCRIPT = """
            local count = #KEYS
            for i = 1, count do
                local current = tonumber(redis.call('GET', KEYS[i]))
                if current == nil then
                    return 'NO:' .. i .. ':0'
                end
                if current < tonumber(ARGV[i]) then
                    return 'NO:' .. i .. ':' .. current
                end
            end
            for i = 1, count do
                redis.call('DECRBY', KEYS[i], tonumber(ARGV[i]))
            end
            return 'OK'
            """;

    private static final String RELEASE_SCRIPT = """
            local count = #KEYS
            for i = 1, count do
                redis.call('INCRBY', KEYS[i], tonumber(ARGV[i]))
            end
            return 'OK'
            """;

    private static final String ADJUST_SCRIPT = """
            local raw = redis.call('GET', KEYS[1])
            if raw == false then
                return 'MISSING'
            end
            local current = tonumber(raw)
            if current == nil then
                return 'MISSING'
            end
            local newValue = current + tonumber(ARGV[1])
            if newValue < 0 then
                return 'NO:' .. current
            end
            redis.call('SET', KEYS[1], newValue)
            return 'OK:' .. newValue
            """;

    private static final RedisScript<String> RESERVE =
            new DefaultRedisScript<>(RESERVE_SCRIPT, String.class);
    private static final RedisScript<String> RELEASE =
            new DefaultRedisScript<>(RELEASE_SCRIPT, String.class);
    private static final RedisScript<String> ADJUST =
            new DefaultRedisScript<>(ADJUST_SCRIPT, String.class);

    private final StringRedisTemplate redis;
    private final String keyPrefix;

    public RedisStockStore(StringRedisTemplate redis,
                           @Value("${titan.stock.key-prefix:titan:stock:}") String keyPrefix) {
        this.redis = Objects.requireNonNull(redis);
        this.keyPrefix = Objects.requireNonNull(keyPrefix);
    }

    @Override
    public ReservationResult reserve(List<StockReservation> reservations) {
        if (reservations == null || reservations.isEmpty()) {
            throw new IllegalArgumentException("At least one reservation is required");
        }
        List<String> keys = reservations.stream().map(r -> key(r.sku())).toList();
        Object[] args = reservations.stream().map(r -> (Object) Integer.toString(r.quantity())).toArray();

        String result = redis.execute(RESERVE, keys, args);
        if ("OK".equals(result)) {
            return ReservationResult.success();
        }
        if (result != null && result.startsWith("NO:")) {
            String[] parts = result.split(":");
            int index = parseIndex(parts, reservations.size());
            long available = parseLong(parts, 2);
            String sku = index > 0 ? reservations.get(index - 1).sku() : null;
            return ReservationResult.insufficient(sku, available);
        }
        throw new IllegalStateException("Unexpected Redis reserve result: " + result);
    }

    @Override
    public void release(List<StockReservation> reservations) {
        if (reservations == null || reservations.isEmpty()) {
            return;
        }
        List<String> keys = reservations.stream().map(r -> key(r.sku())).toList();
        Object[] args = reservations.stream().map(r -> (Object) Integer.toString(r.quantity())).toArray();
        redis.execute(RELEASE, keys, args);
    }

    @Override
    public StockAdjustmentResult adjust(String sku, int delta) {
        String result = redis.execute(ADJUST, List.of(key(sku)), Integer.toString(delta));
        if ("MISSING".equals(result)) {
            return StockAdjustmentResult.missingCounter();
        }
        if (result != null && result.startsWith("OK:")) {
            return StockAdjustmentResult.applied(Long.parseLong(result.substring(3)));
        }
        if (result != null && result.startsWith("NO:")) {
            return StockAdjustmentResult.rejected(Long.parseLong(result.substring(3)));
        }
        throw new IllegalStateException("Unexpected Redis adjust result: " + result);
    }

    @Override
    public long available(String sku) {
        String value = redis.opsForValue().get(key(sku));
        if (value == null) {
            return -1;
        }
        return Long.parseLong(value);
    }

    @Override
    public void reconcile(Map<String, Integer> stockBySku) {
        stockBySku.forEach((sku, available) ->
                redis.opsForValue().set(key(sku), Integer.toString(available)));
        log.info("Reconciled {} stock counters into Redis", stockBySku.size());
    }

    @Override
    public void putIfAbsent(String sku, int available) {
        redis.opsForValue().setIfAbsent(key(sku), Integer.toString(available));
    }

    private String key(String sku) {
        return keyPrefix + sku;
    }

    private static int parseIndex(String[] parts, int max) {
        if (parts.length < 2) {
            return -1;
        }
        try {
            int index = Integer.parseInt(parts[1]);
            return index >= 1 && index <= max ? index : -1;
        } catch (NumberFormatException ex) {
            return -1;
        }
    }

    private static long parseLong(String[] parts, int index) {
        if (parts.length <= index) {
            return 0;
        }
        try {
            return Long.parseLong(parts[index]);
        } catch (NumberFormatException ex) {
            return 0;
        }
    }
}
