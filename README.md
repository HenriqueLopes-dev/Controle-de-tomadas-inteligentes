# Circuito — Controle de tomadas e monitoramento de energia com MQTT

O **Circuito** é uma aplicação web local para controlar tomadas a partir de uma planta interativa e acompanhar quanto cada equipamento consome. Ao clicar em **Ligar**, o painel envia um comando por MQTT e aguarda a confirmação da tomada antes de atualizar seu estado.

A demonstração funciona no Windows com quatro tomadas virtuais: televisor, cafeteira, abajur e computador. Cada uma executa em um processo Python com conexão MQTT própria. A aplicação também oferece integração opcional com tomadas Tasmota de um relé.

## Como executar no Windows

1. Instale o **Python 3.9 ou superior** e o **Eclipse Mosquitto**. O inicializador procura `mosquitto.exe` no `PATH` e na pasta padrão de instalação. [Python para Windows](https://www.python.org/downloads/windows/) · [Eclipse Mosquitto](https://mosquitto.org/download/)
2. Clone o repositório ou use **Code → Download ZIP** no GitHub. Se baixar o ZIP, extraia todos os arquivos em uma pasta com permissão de escrita.
3. Abra a pasta que contém `Iniciar-Painel.bat` e dê dois cliques no arquivo. Pelo PowerShell, na mesma pasta, execute:

   ```powershell
   .\Iniciar-Painel.bat
   ```

4. O inicializador abre o navegador e mostra a URL ao lado de **Painel** no terminal. Se o navegador não abrir, copie esse endereço. O sistema escolhe portas livres quando as preferenciais estão ocupadas.
5. Mantenha o terminal aberto durante o uso. Para encerrar os serviços, pressione **Enter** nessa janela.

A biblioteca MQTT **Eclipse Paho** já acompanha o código em `paho/`. A demonstração local dispensa Docker, Packet Tracer e hardware físico.

## Primeira demonstração

1. Na **Planta da casa**, selecione a **Cafeteira** na cozinha e clique em **Ligar**. Aguarde o estado **Ligada**.
2. Em **Energia**, selecione **Cafeteira → Potência ao vivo**. A curva exibe a carga simulada em torno de 850 W. Selecione **Casa inteira** para consultar o consumo agregado por dia, semana ou faixa de horários.
3. Volte à cafeteira e abra **Programação → Timer**. Escolha **10 segundos**, inicie a contagem e observe a confirmação de desligamento.
4. Em **Monitor MQTT**, filtre por `comando`, `estado` ou `telemetria` para inspecionar as mensagens envolvidas.

## Funcionalidades

- **Planta editável.** Crie cômodos, ajuste as dimensões da grade e arraste tomadas para a posição desejada. O cadastro e a planta ficam salvos entre execuções.
- **Energia e custo.** Consulte potência (W), tensão (V), corrente (A) e consumo acumulado (kWh). Ajuste a tarifa em R$/kWh para estimar o custo e exporte as leituras em CSV.
- **Timer e agendamento.** Ligue por uma duração ou defina os horários de início e término, para uma data ou repetição diária. Intervalos como 22h–6h atravessam a meia-noite. As regras usam o relógio do computador e dependem dos serviços em execução.
- **Disponibilidade.** O painel distingue uma tomada desligada de uma tomada offline. Ao simular uma queda, o broker anuncia a desconexão pelo mecanismo MQTT *Last Will* e a interface bloqueia o acionamento.
- **Integração Tasmota.** Em **Cadastrar tomada real**, informe o endereço e a porta do broker já usado pelo aparelho, o tópico individual e as credenciais, se exigidas. O perfil usa o `FullTopic` padrão `%prefix%/%topic%/`. A leitura de energia requer um aparelho com medidor compatível.

## Arquitetura

```mermaid
flowchart TD
    UI["Navegador: planta e painel"] <-->|HTTP| API["Backend Python e agendador"]
    API <-->|SQL| DB[("SQLite")]
    API <-->|MQTT| MQ["Broker local Mosquitto"]
    MQ <-->|MQTT| SIM["Tomadas virtuais"]
    MQ <-->|MQTT| BR["Ponte Tasmota"]
    BR <-->|MQTT| EXT["Broker do equipamento"]
    EXT <-->|MQTT| REAL["Tomada física compatível"]
```

O navegador se comunica com a API HTTP. O backend publica comandos no broker, recebe confirmações e grava leituras no SQLite. Cada tomada virtual assina seus próprios tópicos. Na integração física, a ponte traduz as mensagens do painel para os tópicos do Tasmota.

### Tópicos MQTT

Cada tomada usa o prefixo `projeto/tomadas/<id>/`. Por exemplo, o comando da cafeteira é publicado em `projeto/tomadas/cafeteira/comando`.

| Sufixo | Conteúdo | Finalidade |
| --- | --- | --- |
| `comando` | `ON` ou `OFF` | Solicitar o acionamento da tomada. |
| `estado` | `ON` ou `OFF` | Confirmar o estado informado pelo dispositivo. |
| `status` | `online` ou `offline` | Informar disponibilidade e quedas de conexão. |
| `config` | Potência nominal em watts | Configurar a carga de uma tomada virtual. |
| `telemetria` | JSON com identificador da amostra, horário e medições | Registrar potência, tensão, corrente e energia do intervalo. |

### Organização dos arquivos

| Arquivo ou pasta | Responsabilidade |
| --- | --- |
| `Iniciar-Painel.bat` | Ponto de entrada no Windows. Localiza o Python e executa o inicializador. |
| `iniciar.py` | Inicia e supervisiona o broker, o servidor web e os processos das tomadas. |
| `app.py` | Implementa a API HTTP e o cliente MQTT do painel. Recebe comandos da interface e registra a telemetria. |
| `modelo.py` | Gerencia o banco SQLite, a planta, os dispositivos e as consultas de consumo. |
| `programacao.py` | Valida timers e intervalos de horário e determina o estado esperado da tomada. |
| `mqtt_base.py` | Centraliza os parâmetros de conexão e a criação de clientes MQTT. |
| `simulador.py` | Representa uma tomada virtual, aplica comandos e publica medições. |
| `conexao_real.py` e `tomada_real.py` | Guardam a configuração da tomada física e implementam a ponte MQTT com o Tasmota. |
| `painel.html`, `estilo.css` e `ui.js` | Implementam a interface, a planta, os gráficos e os formulários. |
| `paho/` | Contém o cliente MQTT distribuído com o projeto e suas licenças. |
| `LEIA-ME.txt` | Manual de operação com detalhes de configuração e demonstração. |
| `dados/` e `logs/` | Pastas criadas na execução para o banco `tomadas.db` e os registros de diagnóstico. |

## Como interpretar as medições

O simulador publica amostras aproximadamente a cada dois segundos. A energia de cada intervalo é calculada por `Wh = potência anterior (W) × duração (s) / 3600`. O painel soma esses intervalos, converte o resultado em kWh e aplica a tarifa configurada.

Por exemplo, uma carga constante de 850 W ligada por 20 minutos consome aproximadamente **0,283 kWh**. Com a tarifa ilustrativa de **R$ 0,90/kWh**, o custo estimado é de **R$ 0,26**.

## Resultados de validação

| Ensaio | Resultado observado |
| --- | --- |
| Consumo agregado | Com amostras de teste de 0,2 e 0,5 kWh pela manhã e 0,4 kWh à noite, o filtro da manhã retornou 0,7 kWh e o total diário retornou 1,1 kWh. |
| Queda e reconexão | Ao encerrar um simulador, o painel sinalizou *offline*. A tomada voltou a responder após a reconexão. |
| Timer e agendamento | Um timer de três segundos gerou confirmações de acionamento e desligamento. A regra de 22h a 6h permaneceu ativa às 5h59 e determinou o desligamento às 6h. |
| Edição da planta | Ampliar a grade de 12 × 8 para 22 × 12 preservou os cômodos e permitiu adicionar uma garagem. |
| Integração Tasmota | Um cliente de teste reproduziu as mensagens do aparelho e confirmou os comandos e a leitura de energia. A validação com uma tomada física permanece pendente. |

## Entrega acadêmica

Projeto final da disciplina **Internet das Coisas: Aplicações e Oportunidades de Negócio**, da **PUC Minas**.

| Material | Conteúdo |
| --- | --- |
| Relatório final | Objetivos, materiais, implementação, resultados e oportunidades de negócio, conforme o modelo da disciplina. |
| Código final | Aplicação web, simuladores, integração MQTT e instruções de execução e arquitetura descritas neste README. |
| Slides da apresentação | Etapas de desenvolvimento, objetivos e resultados, com capturas da aplicação em execução. |
| Vídeo de pitch comercial | Vídeo de até **3 minutos** com o problema, a motivação e a demonstração da solução proposta. |

<!-- Ao publicar os materiais, transforme os títulos da tabela em links para o relatório, os slides e o vídeo. -->

**Prazo de envio:** 01/12/2026. **Datas de apresentação em sala:** 02/12/2026 e 04/12/2026.

**Integrantes:** Caio Henrique Carvalho de Paiva, Henrique Luiz de Almeida Lopes e Flávio de Carvalho Cury.  
**Orientador:** Prof. Claudio Faria.
