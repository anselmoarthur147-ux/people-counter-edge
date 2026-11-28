# People Counter Edge

[![CI](https://github.com/anselmoarthur147-ux/people-counter-edge/actions/workflows/ci.yml/badge.svg)](https://github.com/anselmoarthur147-ux/people-counter-edge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Contagem de pessoas em câmeras IP, processada **100% no dispositivo local** (edge).
O sistema lê o stream RTSP, detecta e rastreia pessoas, conta quem entra e quem sai
por uma linha virtual e guarda **apenas números**. Nenhuma imagem é gravada ou enviada
para a nuvem, e ninguém é identificado.

Pensado para ambientes como recepções de clínicas e lojas, onde se quer saber o fluxo
de pessoas sem abrir mão da privacidade.

**Stack:** Python · PyAV (FFmpeg) · OpenCV · YOLO11 · OpenVINO · ByteTrack · SQLite ·
FastAPI · PostgreSQL · Docker · systemd

## Como funciona

```mermaid
flowchart LR
    CAM[Câmera IP<br/>RTSP] --> CAP[Captura<br/>PyAV + reconexão]
    CAP --> DET[Detecção<br/>YOLO11 em OpenVINO]
    DET --> TRK[Rastreamento<br/>ByteTrack]
    TRK --> CNT[Contagem<br/>linha virtual]
    CNT --> DB[(SQLite local<br/>só números)]
    DB --> API[API local<br/>FastAPI]
    DB -. agregados por minuto .-> PG[(PostgreSQL<br/>nuvem)]

    subgraph Dispositivo de borda
        CAP
        DET
        TRK
        CNT
        DB
        API
    end
```

1. **Captura** (`capture.py`): uma thread decodifica o RTSP com PyAV e mantém só o quadro
   mais recente. Se a inferência atrasar, quadros velhos são descartados em vez de
   enfileirados, então a contagem nunca fica "no passado". Se a câmera cair, a reconexão
   é automática, com espera crescente.
2. **Detecção** (`detector.py`): YOLO11n exportado para OpenVINO. Em produção só o runtime
   do OpenVINO é necessário, sem PyTorch. O pré-processamento (letterbox) e o
   pós-processamento (NMS) são feitos em NumPy/OpenCV.
3. **Rastreamento** (`tracker.py`): o ByteTrack dá um ID temporário a cada pessoa e
   aproveita detecções de baixa confiança para não perder a trilha em oclusões.
4. **Contagem** (`counter.py`): detecta o cruzamento de uma linha virtual pelo ponto de
   apoio da pessoa (base da caixa), com histerese para não contar duas vezes quem para
   em cima da linha.
5. **Armazenamento** (`storage.py`): SQLite em modo WAL, com totais por minuto.
6. **API** (`api.py`): consulta de contagem do dia, série histórica e saúde do serviço.
7. **Sincronização** (`sync.py`): envio opcional dos agregados para um PostgreSQL.
   Funciona offline: sem internet, a contagem continua e o pendente sobe depois.

## Privacidade (LGPD)

A privacidade é uma restrição de projeto, não um complemento:

- os quadros existem só na memória e são descartados após a contagem;
- o banco tem apenas `camera_id`, minuto, entradas e saídas;
- o ID de rastreamento é um número sequencial em memória, sem relação com rosto ou
  aparência, e nunca é gravado;
- a API não tem nenhuma rota que devolva imagem;
- o vídeo de depuração é desligado por padrão e, quando ligado, pixela as pessoas;
- a senha da câmera é mascarada nos logs.

Dois testes automatizados travam essas garantias (`test_schema_stores_only_numbers` e
`test_no_endpoint_serves_images`). Detalhes em [docs/LGPD.md](docs/LGPD.md).

## Começando

Requisitos: Linux, Python 3.10 ou superior.

```bash
git clone https://github.com/anselmoarthur147-ux/people-counter-edge.git
cd people-counter-edge
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,sync,export]"

# 1. Exporta o YOLO11n para OpenVINO (só nesta etapa o PyTorch é usado)
people-counter export --weights yolo11n.pt

# 2. Configura a câmera e a linha de contagem
cp config.example.yaml config.yaml   # a URL também pode vir de PC_CAMERA_SOURCE

# 3. Roda
people-counter run --config config.yaml
```

Sem câmera por perto? Coloque o caminho de um arquivo de vídeo em `camera.source`.

### Calibrando a linha

A linha é definida em coordenadas de 0 a 1, então vale para qualquer resolução:

```yaml
counting:
  line: [[0.10, 0.55], [0.90, 0.55]]   # do ponto 1 ao ponto 2
  inside: right                         # lado "de dentro", olhando do ponto 1 para o 2
```

Para conferir a posição, gere um vídeo de depuração curto (pessoas pixeladas):

```bash
people-counter run --config config.yaml --max-frames 300 --debug-video calibracao.mp4
```

### Docker

```bash
cp .env.example .env            # URL da câmera e chave da API
docker compose up -d            # só o contador
docker compose --profile cloud up -d   # contador + PostgreSQL simulando a nuvem
```

### Serviço no Linux (sem Docker)

Há uma unit do systemd em [`deploy/people-counter.service`](deploy/people-counter.service),
com reinício automático e escrita liberada apenas na pasta de dados:

```bash
sudo cp deploy/people-counter.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now people-counter
journalctl -u people-counter -f
```

## API

Documentação interativa em `http://localhost:8000/docs`.

| Rota | O que devolve |
| --- | --- |
| `GET /health` | estado da câmera, FPS, latência de inferência, idade do último quadro |
| `GET /counts/today` | entradas, saídas e ocupação estimada do dia |
| `GET /counts?start=&end=&granularity=minute\|hour` | série histórica |

```bash
$ curl -s localhost:8000/counts/today -H "X-API-Key: $PC_API_KEY"
{"camera_id":"recepcao","entries":42,"exits":39,"occupancy":3,"people_in_view":2}
```

Por padrão a API escuta só em `127.0.0.1`. Para expor na rede local, defina
`api.host: 0.0.0.0` e uma `api_key`.

## Desempenho

Medido com `people-counter benchmark` (pré-processamento + inferência + NMS, quadro de
1280x720, 300 quadros):

| Modelo | Tamanho | Latência média | p95 | Vazão |
| --- | --- | --- | --- | --- |
| YOLO11n FP32 | 11 MB | 19,4 ms | 23,3 ms | 51,6 FPS |
| YOLO11n INT8 | 3,3 MB | 21,3 ms | 26,0 ms | 47,0 FPS |

Ambiente: VM com 2 vCPUs Intel Xeon 2,30 GHz, sem GPU, OpenVINO 2026.4.

Leitura dos números: nesta máquina a quantização INT8 deixou o modelo 3 vezes menor,
mas não reduziu a latência. O ganho de INT8 depende das instruções da CPU, então a
escolha entre FP32 e INT8 deve ser medida no hardware onde o sistema vai rodar:

```bash
people-counter export --weights yolo11n.pt --int8 --data coco8.yaml
people-counter benchmark --model models/yolo11n_int8_openvino_model/yolo11n.xml
```

A calibração com `coco8` serve só para demonstração. Em produção, o ideal é calibrar
com imagens do próprio ambiente.

## Testes

```bash
pytest          # 70 testes (2 pedem o modelo exportado e um PostgreSQL; sem eles, são pulados)
ruff check .    # lint
```

O que a suíte cobre:

- geometria da contagem: direção, histerese, limites do segmento, várias pessoas;
- pós-processamento do YOLO com tensores sintéticos e o modelo real (quando exportado);
- reconexão da captura, descarte de quadros atrasados e senha fora do log;
- pipeline completo com detector simulado;
- SQLite, retenção, API e sincronização (com PostgreSQL real no CI).

Além dos testes unitários, o pipeline foi validado de ponta a ponta com o modelo real:
um vídeo sintético com três passagens (2 entradas e 1 saída) e um stream RTSP servido
localmente, com queda e retomada do stream para exercitar a reconexão.

## Estrutura

```
src/people_counter/
├── capture.py    # RTSP/arquivo, reconexão, quadro mais recente
├── detector.py   # YOLO em OpenVINO, letterbox e NMS
├── tracker.py    # ByteTrack
├── counter.py    # cruzamento de linha
├── storage.py    # SQLite (agregados por minuto)
├── sync.py       # envio para PostgreSQL e retenção
├── api.py        # FastAPI
├── pipeline.py   # laço principal
├── debug.py      # vídeo de calibração pixelado
├── config.py     # YAML + variáveis de ambiente
└── cli.py        # run | export | benchmark
```

## Limitações e próximos passos

- Ainda não foi validado com câmera física nem com gravações de um ambiente real.
  Falta medir a acurácia da contagem contra uma contagem manual.
- Uma câmera por processo. Para várias câmeras, hoje se sobe um contêiner por câmera.
- Descoberta de câmeras por ONVIF ainda não implementada: a URL RTSP é informada na
  configuração.
- A ocupação é estimada por entradas menos saídas e zera na virada do dia.
- Próximos passos: descoberta ONVIF, zonas poligonais além da linha, calibração INT8
  com dados do ambiente e métricas no formato Prometheus.

## Licença

Código sob licença [MIT](LICENSE). Os pesos do YOLO11 são da Ultralytics e distribuídos
sob AGPL-3.0: para uso comercial, verifique a licença da Ultralytics ou troque o
detector por um modelo com licença compatível. O detector aceita qualquer modelo com
saída no formato YOLO (`1 x (4 + classes) x N`).
