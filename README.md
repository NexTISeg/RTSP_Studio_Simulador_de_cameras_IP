# RTSP Studio 1.1.0 (Beta)

Simulador de câmeras IP de CFTV para testar VMS, NVRs e integrações sem câmeras reais. A partir de arquivos de vídeo, cria até **64 câmeras virtuais** com **RTSP** e **ONVIF**, gerenciadas por uma interface web em português.

## Download
Baixe os instaladores na página de [Releases](../../releases) e confira o hash (SHA-256) antes de instalar.

## Principais recursos
- Até 64 câmeras, vídeo em loop contínuo (sem recodificar quando o H.264 é compatível), stream principal e secundário.
- RTSP (TCP/UDP) com autenticação, descoberta ONVIF (WS-Discovery), perfis, snapshot e **eventos de movimento** (periódicos, aleatórios ou manuais).
- H.264 e H.265, áudio opcional, criação em lote, simulação de falhas, backup e restauração.
- Painel com tema claro/escuro, logs do sistema, HTTPS opcional (autoassinado ou certificado próprio), bloqueio de login opcional e recuperação de senha por perguntas de segurança.

## Requisitos
- Ubuntu 22.04 ou superior (x86_64), desktop ou server, com acesso à internet **durante a instalação**.
- Recomendação de referência para 64 câmeras (estimativa, ajuste conforme seus testes): 4 núcleos ou mais, 8 GB de RAM, SSD e rede gigabit. Vídeos que exigem conversão (outro codec, resolução ou FPS) consomem bem mais CPU; a conversão é feita uma única vez por vídeo.
- Docker e Compose são instalados automaticamente.
- **Windows 10 ou 11 (x64):** instalador próprio, sem Docker (veja Instalação).

## Capturas de tela

### Tela de Login
![Tela de Login](screenshots/telalogin.png)

### Página Inicial
![Página Inicial](screenshots/paginainicial.png)

### Gerenciamento de Vídeos
![Gerenciamento de Vídeos](screenshots/videos.png)

### Configurações
![Configurações](screenshots/configuração.png)

## Instalação
**Ubuntu (.deb):**
```
sudo apt install ./rtsp-studio-1.1.0-beta_amd64.deb
```
O pacote instala e configura tudo durante o próprio `apt install` (leva alguns minutos e o andamento aparece no terminal). Depois, abra **RTSP Studio** no menu de aplicativos: o painel abre no navegador. Se a configuração automática falhar, um assistente gráfico tenta de novo na primeira abertura.

**Ubuntu server ou pacote .zip:**
```
unzip rtsp-studio-1.1.0-beta.zip && cd rtsp-studio-1.1.0-beta
sudo bash install.sh
```

**Windows 10/11:** baixe `RTSP-Studio-Setup-1.1.0-beta.exe` nas [Releases](../../releases) e execute como administrador. Escolha a pasta do programa e a pasta de dados; o programa roda como serviço do Windows e inicia junto com o computador. O instalador não é assinado digitalmente, então o SmartScreen pode avisar: use **Mais informações > Executar assim mesmo**.

## Primeiro acesso
Usuário **admin**, senha **admin**. O sistema exige a troca da senha no primeiro login (mínimo 6 caracteres, 1 maiúscula, 1 número e 1 caractere especial) e oferece três perguntas de segurança para recuperação.
O painel abre em `http://IP_DO_SERVIDOR:8080` (a porta muda se estiver ocupada; o instalador informa). RTSP: `rtsp://IP:8554/camera1`. ONVIF: uma porta por câmera, a partir de 8001.

## Uso rápido
1. Aba **Vídeos**: envie arquivos (ou copie para `/opt/simulador-cctv/data/videos`).
2. Aba **Câmeras**: adicione uma câmera ou use **Criar em lote**.
3. No VMS, adicione por ONVIF (descoberta automática) ou pela URL RTSP.

## Compatibilidade testada
| Equipamento | Resultado | Observação |
|---|---|---|
| NVR Intelbras iNVD 5132 | Funciona | Autenticação RTSP "Somente Basic" (padrão) |
| DVR Hikvision (adição por ONVIF) | Funciona | Exige "Somente Basic" (padrão); o Digest foi recusado pelo equipamento |

Observações:
- A autenticação RTSP é uma configuração global do servidor, não por câmera. No modo Basic a senha trafega sem criptografia na rede, então use apenas em rede de testes confiável.
- Em **Editar câmera**, a senha pode ser exigida separadamente no ONVIF e no RTSP.
- Em **Configurações > Clientes conectados**, veja o IP, a câmera e o stream de quem está assistindo.
- Se um equipamento recusar o login RTSP ("authentication error" no log do servidor), teste os modos Somente Basic e Somente Digest.
- Em **Configurações > Geral**, a chave "Registrar requisições ONVIF nos logs" mostra no painel o que cada equipamento pede e por que é recusado.

## HTTPS
Em **Configurações > Geral > HTTPS** o painel passa a abrir em `https://IP:porta` (certificado autoassinado ou próprio). Quem digitar `http://` é redirecionado. O navegador avisa sobre o certificado autoassinado na primeira visita.

## Manual
O manual completo está no próprio painel: **Configurações > Ajuda**.

## Atualização
- .deb: instale o novo pacote por cima (`sudo apt install ./novo.deb`). Câmeras e configurações são mantidas.
- .zip: rode `sudo bash install.sh` da nova pasta.
- Windows: execute o novo instalador por cima (os dados são mantidos).

## Desinstalação
- Menu de aplicativos > **Desinstalar RTSP Studio** (permite manter ou apagar os dados).
- `sudo apt remove rtsp-studio` mantém os dados; `sudo apt purge rtsp-studio` apaga tudo.
- Pacote .zip: `sudo bash uninstall.sh` (mantém os dados) ou `sudo bash uninstall.sh --purge`.
- Windows: Configurações > Aplicativos (o desinstalador pergunta se deve apagar os dados).
Somente recursos do RTSP Studio são removidos; outros containers e imagens não são tocados.

## Limitações conhecidas (beta)
- ONVIF compatível com o básico do Profile S, **sem certificação**; os eventos podem variar entre VMS.
- Snapshot ONVIF com autenticação Basic. Falha simulada derruba o vídeo, mas o ONVIF continua respondendo.
- H.265 pode não abrir no player do navegador (o RTSP funciona).
- Não foi validado em todos os VMS. A versão para Windows também é beta.
- Em Wi-Fi, a descoberta ONVIF (multicast) pode falhar; prefira cabo.

## Suporte e licença
Contato: https://nextiseg.site. Uso sujeito a `LICENSE.txt` e `TERMOS-DE-USO-BETA.txt`. Componentes de terceiros: `THIRD-PARTY-NOTICES.txt`.
