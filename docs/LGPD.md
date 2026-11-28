# Privacidade e LGPD

Este documento explica as decisões de projeto ligadas à Lei Geral de Proteção de Dados
(Lei nº 13.709/2018). Ele descreve o que o software faz. Não é parecer jurídico: a
adequação de uma instalação específica depende de avaliação do controlador e do seu
encarregado de dados.

## Ponto de partida

A imagem de uma pessoa é dado pessoal. Mesmo que o sistema não grave nada, capturar e
processar o vídeo já é tratamento de dados. O objetivo do projeto é reduzir esse
tratamento ao mínimo necessário para a finalidade (contar pessoas) e fazer com que o
resultado guardado não permita identificar ninguém.

## O que o sistema faz com os dados

| Etapa | Dado | Onde fica | Por quanto tempo |
| --- | --- | --- | --- |
| Captura | quadro de vídeo | memória RAM do dispositivo | milissegundos, até o quadro seguinte |
| Detecção | caixas (posição das pessoas) | memória RAM | um quadro |
| Rastreamento | ID sequencial + posição recente | memória RAM | enquanto a pessoa está na cena |
| Contagem | evento "entrada" ou "saída" | somado ao minuto corrente | não guardado individualmente |
| Armazenamento | entradas e saídas por minuto | SQLite local | `retention_days` (padrão: 90 dias) |
| Nuvem | os mesmos agregados | PostgreSQL | definido pelo controlador |

O que **não** existe em nenhum ponto: gravação de vídeo, fotos, reconhecimento facial,
vetores de aparência (re-identificação), ou qualquer chave que ligue um evento a uma
pessoa.

## Relação com a LGPD

- **Finalidade e adequação (art. 6º, I e II):** o tratamento serve a uma finalidade
  única e declarada, a contagem de fluxo.
- **Necessidade (art. 6º, III):** só é tratado o mínimo necessário. O vídeo não é
  retido porque a finalidade não exige retenção.
- **Dados anonimizados (art. 12):** o que é guardado e enviado são contagens agregadas
  por minuto, sem vínculo com indivíduos.
- **Segurança e prevenção (art. 6º, VII e VIII; art. 46):** processamento local, API
  restrita a `127.0.0.1` por padrão, chave de API opcional, credenciais fora do
  repositório e mascaradas nos logs, serviço sem privilégios de root.
- **Privacidade desde a concepção (art. 46, § 2º):** as garantias estão na arquitetura
  e são verificadas por testes automatizados.

## Garantias verificadas por teste

| Garantia | Teste |
| --- | --- |
| O banco só tem colunas numéricas e de controle | `test_schema_stores_only_numbers` |
| A API não tem rota que devolva imagem | `test_no_endpoint_serves_images` |
| A senha da câmera não aparece em log | `test_camera_password_never_reaches_the_log` |
| Por padrão a API não é exposta na rede | `test_defaults` |

## Pontos de atenção

- **Agregados de baixo volume:** em um ambiente com pouquíssimo movimento, uma contagem
  por minuto pode, combinada com outra fonte (uma agenda de atendimentos, por exemplo),
  indicar a presença de alguém. Se isso for um risco, aumente a granularidade do envio
  para hora ou dia.
- **Vídeo de depuração:** a opção `--debug-video` grava quadros com as pessoas
  pixeladas. É para calibrar a linha durante a instalação e deve ser apagado depois.
- **Responsabilidades de quem instala:** sinalização de que o ambiente tem câmeras,
  definição da base legal, registro das operações de tratamento e controle de acesso
  físico ao dispositivo continuam sendo deveres do controlador.
- **A câmera em si:** se a câmera ou o gravador (NVR) já gravam vídeo por outro motivo,
  esse tratamento é separado e não é coberto por este software.
