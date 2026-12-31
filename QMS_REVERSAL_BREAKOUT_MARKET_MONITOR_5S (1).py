# -*- coding: utf-8 -*-
"""
QMS REVERSAL + BREAKOUT PRO 5S + MARKET MONITOR
Pydroid 3 + IQ Option | SOMENTE LEITURA

- Analisa candles fechados de 5 segundos.
- Estratégias: REVERSÃO e ROMPIMENTO.
- Painel contínuo de situação do mercado no terminal do Pydroid.
- Não envia ordens, não altera saldo e não cria candles artificiais.
- Registra sinais em CSV.
"""

import csv
import getpass
import os
import time
from datetime import datetime

try:
    from iqoptionapi.stable_api import IQ_Option
except ImportError:
    print("\nBiblioteca iqoptionapi não encontrada.")
    print("No Pydroid 3, instale: iqoptionapi websocket-client")
    raise

# ==========================================================
# CONFIGURAÇÃO
# ==========================================================
ATIVO_PADRAO = "EURUSD"
INTERVALO = 5
QUANTIDADE_CANDLES = 180
CONTA = "PRACTICE"                 # Use PRACTICE durante os testes
INTERVALO_ANALISE = 1
ARQUIVO_LOG = "qms_reversao_rompimento_5s.csv"

EMA_RAPIDA = 5
EMA_LENTA = 13
ATR_PERIODO = 14
ESTRUTURA_PERIODO = 20
PIVO_PERIODO = 30

# Reversão
PROXIMIDADE_NIVEL_ATR = 0.30
PAVIO_MINIMO_PCT = 40.0
CORPO_MAXIMO_REVERSAO_PCT = 55.0
TOLERANCIA_TOPO_FUNDO_PCT = 0.15

# Rompimento
CORPO_MINIMO_ROMPIMENTO_PCT = 50.0
FECHAMENTO_MINIMO_PCT = 72.0
FOLGA_ROMPIMENTO_ATR = 0.08
AMPLITUDE_MAXIMA_ATR = 2.5

PONTUACAO_MINIMA = 65
COOLDOWN_CANDLES = 2

# Painel de mercado
PAINEL_ATIVO = True
HISTORICO_FORCA = 5
LIMIAR_TENDENCIA_ATR = 0.08
LIMIAR_LATERAL_ATR = 0.035


# ==========================================================
# CÁLCULOS
# ==========================================================
def ema_series(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def atr_series(highs, lows, closes, period):
    tr = []
    for i in range(len(closes)):
        if i == 0:
            tr.append(highs[i] - lows[i])
        else:
            tr.append(max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1])
            ))
    out = [None] * len(closes)
    if len(tr) < period:
        return out
    prev = sum(tr[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(tr)):
        prev = ((prev * (period - 1)) + tr[i]) / period
        out[i] = prev
    return out


def safe_div(a, b, fallback=0.0):
    return a / b if abs(b) > 1e-12 else fallback


def media(valores):
    return sum(valores) / len(valores) if valores else 0.0


def ensure_log():
    if not os.path.exists(ARQUIVO_LOG):
        with open(ARQUIVO_LOG, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                "horario_local", "ativo", "periodo_segundos",
                "timestamp_candle", "sinal", "estrategia", "pontuacao",
                "preco_fechamento", "nivel_rompido_ou_testado", "atr",
                "ema5", "ema13", "observacao"
            ])


def log_signal(row):
    with open(ARQUIVO_LOG, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(row)


# ==========================================================
# LEITURA DA SITUAÇÃO DO MERCADO
# ==========================================================
def market_status(closes, highs, lows, ef, es, atrs, i,
                  support, resistance, close_pos, body_pct):
    atr = max(atrs[i], 1e-12)
    preco = closes[i]
    gap = ef[i] - es[i]

    # Tendência usa alinhamento e inclinação das médias.
    slope_fast = ef[i] - ef[max(0, i - HISTORICO_FORCA)]
    slope_slow = es[i] - es[max(0, i - HISTORICO_FORCA)]
    aligned_up = ef[i] > es[i]
    aligned_down = ef[i] < es[i]

    if aligned_up and slope_fast > atr * LIMIAR_TENDENCIA_ATR:
        trend = "ALTA"
    elif aligned_down and slope_fast < -atr * LIMIAR_TENDENCIA_ATR:
        trend = "BAIXA"
    elif abs(gap) < atr * LIMIAR_LATERAL_ATR:
        trend = "LATERAL"
    else:
        trend = "TRANSICAO"

    # Força baseada na separação das médias e na inclinação.
    strength_value = (abs(gap) + abs(slope_fast)) / atr
    if strength_value >= 0.55:
        strength = "FORTE"
    elif strength_value >= 0.22:
        strength = "MODERADA"
    else:
        strength = "FRACA"

    # Volatilidade compara ATR atual com a média recente do ATR.
    valid_atr = [x for x in atrs[max(0, i - 39):i + 1] if x is not None]
    atr_mean = media(valid_atr)
    volatility_ratio = safe_div(atr, atr_mean, 1.0)

    if volatility_ratio >= 1.80:
        volatility = "EXTREMA"
    elif volatility_ratio >= 1.30:
        volatility = "ELEVADA"
    elif volatility_ratio <= 0.70:
        volatility = "BAIXA"
    else:
        volatility = "NORMAL"

    # Posição do preço em relação aos níveis calculados com candles anteriores.
    dist_res = resistance - preco
    dist_sup = preco - support
    if preco > resistance:
        structure = "ACIMA DA RESISTENCIA"
    elif preco < support:
        structure = "ABAIXO DO SUPORTE"
    elif dist_res <= atr * PROXIMIDADE_NIVEL_ATR:
        structure = "PROXIMO DA RESISTENCIA"
    elif dist_sup <= atr * PROXIMIDADE_NIVEL_ATR:
        structure = "PROXIMO DO SUPORTE"
    else:
        structure = "ENTRE SUPORTE E RESISTENCIA"

    # Momento: não é previsão; resume alinhamento, volatilidade e posição.
    if volatility == "EXTREMA":
        moment = "EVITAR - VOLATILIDADE EXTREMA"
    elif trend == "LATERAL" and strength == "FRACA":
        moment = "AGUARDAR - MERCADO LATERAL"
    elif trend == "TRANSICAO":
        moment = "AGUARDAR - TENDENCIA SEM CONFIRMACAO"
    elif volatility == "ELEVADA" and body_pct > 85:
        moment = "AGUARDAR - CANDLE MUITO AMPLO"
    elif trend in ("ALTA", "BAIXA") and strength in ("FORTE", "MODERADA"):
        moment = "DIRECAO DEFINIDA - ESPERAR SETUP QMS"
    else:
        moment = "AGUARDAR - SEM VANTAGEM CLARA"

    return {
        "trend": trend,
        "strength": strength,
        "volatility": volatility,
        "structure": structure,
        "moment": moment,
        "atr_mean": atr_mean,
        "volatility_ratio": volatility_ratio,
        "slope_fast": slope_fast,
        "slope_slow": slope_slow,
    }


# ==========================================================
# ESTRATÉGIAS: REVERSÃO E ROMPIMENTO
# ==========================================================
def analyze(candles):
    candles = sorted(candles, key=lambda x: x["from"])
    if len(candles) < 60:
        return None

    opens = [float(x["open"]) for x in candles]
    closes = [float(x["close"]) for x in candles]
    highs = [float(x["max"]) for x in candles]
    lows = [float(x["min"]) for x in candles]
    stamps = [int(x["from"]) for x in candles]

    i = len(candles) - 1
    ef = ema_series(closes, EMA_RAPIDA)
    es = ema_series(closes, EMA_LENTA)
    atrs = atr_series(highs, lows, closes, ATR_PERIODO)
    if ef[i] is None or es[i] is None or atrs[i] is None:
        return None

    o, h, l, c = opens[i], highs[i], lows[i], closes[i]
    atr = max(atrs[i], abs(c) * 1e-7, 1e-10)
    rng = max(h - l, 1e-10)
    body = abs(c - o)
    upper_wick = h - max(o, c)
    lower_wick = min(o, c) - l
    body_pct = body / rng * 100
    upper_pct = upper_wick / rng * 100
    lower_pct = lower_wick / rng * 100
    close_pos = (c - l) / rng * 100

    # Níveis calculados apenas com candles anteriores.
    a = max(0, i - ESTRUTURA_PERIODO)
    b = max(0, i - PIVO_PERIODO)
    resistance = max(highs[a:i])
    support = min(lows[a:i])
    prior_high = max(highs[b:i])
    prior_low = min(lows[b:i])

    ema_up = ef[i] > es[i]
    ema_down = ef[i] < es[i]

    # -------- REVERSÃO --------
    near_resistance = h >= resistance - atr * PROXIMIDADE_NIVEL_ATR
    near_support = l <= support + atr * PROXIMIDADE_NIVEL_ATR

    reject_top = (
        near_resistance
        and upper_pct >= PAVIO_MINIMO_PCT
        and body_pct <= CORPO_MAXIMO_REVERSAO_PCT
        and upper_pct >= lower_pct + 8
        and c < o
        and close_pos <= 45
        and c < resistance
    )
    reject_bottom = (
        near_support
        and lower_pct >= PAVIO_MINIMO_PCT
        and body_pct <= CORPO_MAXIMO_REVERSAO_PCT
        and lower_pct >= upper_pct + 8
        and c > o
        and close_pos >= 55
        and c > support
    )

    double_top = (
        near_resistance
        and safe_div(abs(h - prior_high), max(abs(prior_high), 1e-10)) * 100
            <= TOLERANCIA_TOPO_FUNDO_PCT
    )
    double_bottom = (
        near_support
        and safe_div(abs(l - prior_low), max(abs(prior_low), 1e-10)) * 100
            <= TOLERANCIA_TOPO_FUNDO_PCT
    )

    reversal_put_score = (
        (35 if reject_top else 0)
        + (20 if double_top else 0)
        + (15 if ema_up else 0)
        + (15 if c < closes[i - 1] else 0)
        + (15 if upper_pct >= 55 and body_pct <= 40 else 0)
    )
    reversal_call_score = (
        (35 if reject_bottom else 0)
        + (20 if double_bottom else 0)
        + (15 if ema_down else 0)
        + (15 if c > closes[i - 1] else 0)
        + (15 if lower_pct >= 55 and body_pct <= 40 else 0)
    )

    reversal_put = reject_top and reversal_put_score >= PONTUACAO_MINIMA
    reversal_call = reject_bottom and reversal_call_score >= PONTUACAO_MINIMA

    # -------- ROMPIMENTO --------
    buffer = atr * FOLGA_ROMPIMENTO_ATR
    breakout_up = (
        c > resistance + buffer
        and c > o
        and body_pct >= CORPO_MINIMO_ROMPIMENTO_PCT
        and close_pos >= FECHAMENTO_MINIMO_PCT
        and rng <= atr * AMPLITUDE_MAXIMA_ATR
    )
    breakout_down = (
        c < support - buffer
        and c < o
        and body_pct >= CORPO_MINIMO_ROMPIMENTO_PCT
        and close_pos <= (100 - FECHAMENTO_MINIMO_PCT)
        and rng <= atr * AMPLITUDE_MAXIMA_ATR
    )

    breakout_call_score = (
        (35 if c > resistance + buffer else 0)
        + (25 if body_pct >= CORPO_MINIMO_ROMPIMENTO_PCT else 0)
        + (20 if close_pos >= FECHAMENTO_MINIMO_PCT else 0)
        + (10 if ema_up else 0)
        + (10 if rng <= atr * AMPLITUDE_MAXIMA_ATR else 0)
    )
    breakout_put_score = (
        (35 if c < support - buffer else 0)
        + (25 if body_pct >= CORPO_MINIMO_ROMPIMENTO_PCT else 0)
        + (20 if close_pos <= 100 - FECHAMENTO_MINIMO_PCT else 0)
        + (10 if ema_down else 0)
        + (10 if rng <= atr * AMPLITUDE_MAXIMA_ATR else 0)
    )

    breakout_call = breakout_up and breakout_call_score >= PONTUACAO_MINIMA
    breakout_put = breakout_down and breakout_put_score >= PONTUACAO_MINIMA

    candidates = []
    if reversal_call:
        candidates.append(("CALL", "REVERSAO", reversal_call_score, support,
                           "Rejeicao de suporte/fundo"))
    if reversal_put:
        candidates.append(("PUT", "REVERSAO", reversal_put_score, resistance,
                           "Rejeicao de resistencia/topo"))
    if breakout_call:
        candidates.append(("CALL", "ROMPIMENTO", breakout_call_score, resistance,
                           "Fechamento forte acima da resistencia"))
    if breakout_put:
        candidates.append(("PUT", "ROMPIMENTO", breakout_put_score, support,
                           "Fechamento forte abaixo do suporte"))

    if not candidates:
        signal, strategy, score, level, note = (
            "SEM SINAL", "—", 0, "", "Sem condicao valida"
        )
    elif len({x[0] for x in candidates}) > 1:
        signal, strategy, score, level, note = (
            "SEM SINAL", "CONFLITO", 0, "", "Reversao e rompimento conflitantes"
        )
    else:
        candidates.sort(key=lambda x: (x[2], x[1] == "ROMPIMENTO"), reverse=True)
        signal, strategy, score, level, note = candidates[0]

    market = market_status(
        closes, highs, lows, ef, es, atrs, i,
        support, resistance, close_pos, body_pct
    )

    return {
        "timestamp": stamps[i],
        "signal": signal,
        "strategy": strategy,
        "score": score,
        "close": c,
        "level": level,
        "atr": atr,
        "ema_fast": ef[i],
        "ema_slow": es[i],
        "note": note,
        "resistance": resistance,
        "support": support,
        "reversal_call_score": reversal_call_score,
        "reversal_put_score": reversal_put_score,
        "breakout_call_score": breakout_call_score,
        "breakout_put_score": breakout_put_score,
        "body_pct": body_pct,
        "market": market,
    }


# ==========================================================
# PAINEL DO TERMINAL
# ==========================================================
def clear_screen():
    # Sequencia ANSI: limpa o terminal sem instalar bibliotecas extras.
    print("\033[2J\033[H", end="")


def show_dashboard(asset, result, stamp, connection_text="CONECTADO"):
    m = result["market"]
    print("=" * 66)
    print("                 QMS MARKET MONITOR 5S")
    print("=" * 66)
    print(f" ATIVO: {asset:<15} CONTA: {CONTA:<12} STATUS: {connection_text}")
    print(f" ULTIMO CANDLE FECHADO: {stamp}")
    print("-" * 66)
    print("              SITUACAO GERAL DO MERCADO")
    print("-" * 66)
    print(f" TENDENCIA............. {m['trend']}")
    print(f" FORCA................. {m['strength']}")
    print(f" VOLATILIDADE.......... {m['volatility']}")
    print(f" ESTRUTURA............. {m['structure']}")
    print(f" MOMENTO OPERACIONAL... {m['moment']}")
    print("-" * 66)
    print("              DADOS TECNICOS")
    print("-" * 66)
    print(f" PRECO................. {result['close']:.6f}")
    print(f" EMA 5 / EMA 13........ {result['ema_fast']:.6f} / {result['ema_slow']:.6f}")
    print(f" SUPORTE............... {result['support']:.6f}")
    print(f" RESISTENCIA........... {result['resistance']:.6f}")
    print(f" ATR................... {result['atr']:.6f}")
    print(f" RELACAO ATR........... {m['volatility_ratio']:.2f}x da media recente")
    print("-" * 66)
    print("              ESTRATEGIAS QMS")
    print("-" * 66)
    print(f" REVERSAO CALL / PUT... {result['reversal_call_score']} / {result['reversal_put_score']}")
    print(f" ROMPIMENTO CALL / PUT. {result['breakout_call_score']} / {result['breakout_put_score']}")
    print(f" SINAL................. {result['signal']}")
    print(f" ESTRATEGIA............ {result['strategy']}")
    print(f" PONTUACAO............. {result['score']}")
    print(f" OBSERVACAO............ {result['note']}")
    print("-" * 66)
    print(" SOMENTE LEITURA | Nenhuma ordem sera enviada")
    print(" Atualizacao: a cada candle fechado de 5 segundos")
    print(" Para encerrar: CTRL+C")
    print("=" * 66)


# ==========================================================
# CONEXÃO E MONITORAMENTO
# ==========================================================
def main():
    print("=" * 60)
    print(" QMS REVERSAL + BREAKOUT PRO 5S + MARKET MONITOR")
    print(" IQ Option | Pydroid 3 | SOMENTE LEITURA")
    print("=" * 60)

    email = input("Email da IQ Option: ").strip()
    password = getpass.getpass("Senha da IQ Option: ")
    asset = input(f"Ativo [{ATIVO_PADRAO}]: ").strip().upper() or ATIVO_PADRAO

    if not email or not password:
        print("Email e senha sao obrigatorios.")
        return

    print("\nConectando...")
    iq = IQ_Option(email, password)
    ok, reason = iq.connect()
    if not ok:
        print("Falha na conexao:", reason)
        return

    try:
        iq.change_balance(CONTA)
    except Exception as exc:
        print("Aviso ao selecionar conta:", repr(exc))

    print("Conectado | Conta:", CONTA, "| Ativo:", asset)
    print("Candles:", INTERVALO, "segundos | Somente candles fechados")
    print("Estrategias ativas: REVERSAO e ROMPIMENTO")
    print("Painel de mercado: ATIVO")
    print("Ordens automaticas: DESATIVADAS")
    ensure_log()

    last_candle = None
    last_signal_candle = -10**12
    last_signal_direction = None
    errors = 0

    try:
        while True:
            try:
                raw = iq.get_candles(
                    asset, INTERVALO, QUANTIDADE_CANDLES, time.time()
                )
                if not raw:
                    print("Sem candles recebidos; nova tentativa...")
                    time.sleep(INTERVALO_ANALISE)
                    continue

                now = time.time()
                closed = [
                    x for x in raw
                    if float(x.get("to", x.get("from", 0) + INTERVALO)) <= now
                ]
                result = analyze(closed)
                if result is None:
                    time.sleep(INTERVALO_ANALISE)
                    continue

                candle_id = result["timestamp"]
                if candle_id == last_candle:
                    time.sleep(INTERVALO_ANALISE)
                    continue
                last_candle = candle_id

                stamp = datetime.fromtimestamp(candle_id).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )

                # Cooldown evita repetir sinal da mesma direcao em candles seguidos.
                signal_to_show = result["signal"]
                if signal_to_show != "SEM SINAL":
                    same_direction = signal_to_show == last_signal_direction
                    if (candle_id - last_signal_candle <
                            COOLDOWN_CANDLES * INTERVALO and same_direction):
                        result["signal"] = "SEM SINAL"
                        result["strategy"] = "COOLDOWN"
                        result["score"] = 0
                        result["note"] = "Sinal repetido bloqueado pelo cooldown"
                    else:
                        log_signal([
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            asset, INTERVALO, candle_id, result["signal"],
                            result["strategy"], result["score"], result["close"],
                            result["level"], result["atr"], result["ema_fast"],
                            result["ema_slow"], result["note"]
                        ])
                        last_signal_candle = candle_id
                        last_signal_direction = signal_to_show

                if PAINEL_ATIVO:
                    clear_screen()
                    show_dashboard(asset, result, stamp)
                else:
                    print(stamp, asset, result["signal"], result["market"]["trend"])

                errors = 0
                time.sleep(INTERVALO_ANALISE)

            except KeyboardInterrupt:
                print("\nMonitoramento encerrado pelo usuario.")
                break
            except Exception as exc:
                errors += 1
                print("Erro de leitura/analise:", repr(exc))
                if errors >= 5:
                    print("Verifique conexao, ativo e compatibilidade da biblioteca.")
                    errors = 0
                time.sleep(3)
    finally:
        try:
            iq.api.close()
        except Exception:
            pass
        print("Conexao encerrada. Nenhuma ordem foi enviada.")


if __name__ == "__main__":
    main()
