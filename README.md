# 🎮 DS4 Battery — Monitor de Bateria para Controles DualShock 4 (PS4)

Utilitário leve para **Windows 10/11**, escrito em **Python puro (zero dependências externas)**, que exibe a porcentagem de bateria de controles **DualShock 4** (originais e genéricos/paralelos) conectados via **Bluetooth** ou **USB** em um pop-up flutuante ou direto no terminal.

<p align="center">
  <img src="assets/preview.svg" alt="Preview do pop-up DS4 Battery" width="436">
</p>

---

## 🤔 Por que o Windows não mostra a bateria do controle PS4 no Bluetooth?

Fones de ouvido e caixas de som Bluetooth usam perfis padrão (*GATT Battery Service* ou *Hands-Free Profile*), que o Windows lê nativamente nas configurações.

Já os controles **DualShock 4** (incluindo modelos genéricos) não expõem esse serviço padrão:
1. Ao parear via Bluetooth, o controle começa enviando apenas o pacote básico (`HID Report 0x01`), que **não contém** informações de bateria.
2. Para liberar a leitura da bateria, o computador precisa solicitar o *Feature Report* de calibração (`0x02` / `0x05`) via API HID do Windows (`hid.dll`).
3. A partir daí, o controle passa a enviar o relatório estendido (`HID Report 0x11`), informando o nível de bateria e o estado de carregamento no **byte 32** (ou **byte 30** quando conectado via cabo USB).

Este projeto faz essa leitura diretamente via `ctypes` (`setupapi.dll`, `hid.dll`, `kernel32.dll`) em modo compartilhado, **sem interferir em jogos, Steam ou DS4Windows**.

---

## ✨ Recursos

- **Zero dependências externas:** usa apenas a biblioteca padrão do Python (`ctypes`, `tkinter`, `json`, `zlib`).
- **Pop-up estilo Windows 11 Flyout:** cantos arredondados nativos (DWM), tema escuro e abertura no canto inferior direito acima da barra de tarefas.
- **Suporte a múltiplos controles:** identifica e separa automaticamente 2 ou mais controles pelo número de série/endereço Bluetooth, mantendo cada um no seu card.
- **Atualização automática:** verifica os controles a cada **3 segundos** (ao ligar o controle pelo botão PS ou plugar o cabo USB, o card atualiza sozinho).
- **Memória da última leitura:** salva os controles reconhecidos e a última porcentagem lida em `controllers_config.json`.
- **Nomes personalizados:** clique no nome do controle (`Controle 1 ✎`) para renomeá-lo.
- **Cor da Lightbar (LED):** clique no ícone do controle ou na bolinha colorida ao lado do nome para escolher entre 9 cores intensas (**Azul, Roxo, Ciano, Verde, Rosa, Vermelho, Laranja, Amarelo, Branco**) ou qualquer cor personalizada no botão **`+`**. O desenho do controle no pop-up acompanha a cor escolhida, e ela fica salva para ser aplicada automaticamente ao conectar!
- **Trocar cor pelo Touchpad:** com o pop-up aberto, clicar no botão do **Touchpad** no controle alterna automaticamente o LED dele pelas 9 cores principais do painel.
- **Desligar controles com 1 clique:** quando houver controles conectados via Bluetooth, aparece o botão **`⏻ Desligar`** no cabeçalho — ao clicar, o Windows encerra a conexão Bluetooth de todos os controles de uma vez e eles desligam sozinhos em ~2 segundos (sem precisar segurar o botão PS por 30s).
- **Modo Terminal (`--cli` / `--cor` / `--desligar`):** exibe barras de bateria coloridas direto no PowerShell/CMD, muda a cor do LED ou desliga o controle pelo terminal.
- **Ícones gerados via código:** o script `generate_assets.py` desenha os ícones `.png` e `.ico` do DualShock 4 matematicamente, sem precisar de arquivos externos.

---

## 📋 Pré-requisitos

- **Windows 10 ou Windows 11**
- **Python 3.10+** instalado com o `tkinter` padrão (incluído no instalador oficial de [python.org](https://www.python.org/downloads/)).
  > Durante a instalação do Python, marque a opção **"Add python.exe to PATH"**.

---

## 🚀 Instalação Rápida

1. Clone ou baixe este repositório:
   ```powershell
   git clone https://github.com/andreyquerino/ds4-battery.git
   cd ds4-battery
   ```
2. Dê dois cliques em **`INSTALAR.bat`** (ou execute no terminal):
   ```powershell
   .\INSTALAR.bat
   ```

O instalador faz automaticamente:
- Adiciona a pasta `bin\` ao `PATH` do seu usuário (habilitando os comandos globais `controles` e `ds4bat`).
- Cria o atalho **`Controles PS4`** na sua Área de Trabalho com o ícone personalizado.

---

## 🎮 Como Usar

### Pelo atalho na Área de Trabalho
Clique duas vezes no ícone **`Controles PS4`** (ou execute `controles.pyw` na pasta do projeto) para abrir o pop-up sem janela de console.

### Pelo Terminal ou Executar (`Win + R`)
Em qualquer pasta do PowerShell, CMD ou na janela `Win + R`:

```powershell
# Abre o pop-up flutuante
controles
# ou
ds4bat

# Exibe as porcentagens direto no terminal
controles --cli

# Altera a cor do LED de um controle (ex: Controle 1 azul, Controle 2 vermelho)
controles --cor 1 azul
controles --cor 2 #EF4444

# Desliga um controle Bluetooth (ou todos de uma vez)
controles --desligar 1
controles --desligar todos
```

*(Nota: se você já estava com um terminal aberto antes de rodar o instalador, abra um novo terminal para carregar o `PATH` atualizado.)*

### Atalhos dentro do Pop-up
- **Clique na bolinha de cor ou no ícone do controle**: abre a paleta de cores do LED (e o botão `+` para cor personalizada).
- **Clique no nome (`Controle 1 ✎`)**: renomeia o controle (`Enter` salva, `Esc` cancela).
- **`F5` ou botão `↻`**: força uma atualização imediata.
- **`Esc` ou botão `✕`**: fecha o pop-up.
- **Arrastar pelo cabeçalho/rodapé**: move o pop-up para qualquer posição da tela.

---

## 📁 Estrutura do Projeto

```text
ds4-battery/
├── app.py                 # Interface gráfica (Tkinter + DWM Win11) e modo --cli
├── ds4_hid.py             # Leitor nativo HID/SetupAPI para DualShock 4 / DualSense
├── generate_assets.py     # Gerador procedural dos ícones PNG e ICO (sem Pillow)
├── controles.pyw          # Lançador sem janela de console
├── INSTALAR.bat           # Instalador 1-clique para Windows
├── instalar.ps1           # Script PowerShell que configura PATH e atalho
├── bin/
│   ├── controles.cmd      # Comando global 'controles'
│   └── ds4bat.cmd         # Alias global 'ds4bat'
└── assets/                # Ícones gerados (.png e .ico)
```

---

## 🔧 Solução de Problemas

- **O controle aparece como "Desconectado" mesmo pareado:**  
  Controles genéricos entram em modo de economia de energia rapidamente quando ficam ociosos. Pressione o botão **PS** para acordar o controle e aguarde até 3 segundos (ou aperte `F5`).
- **A porcentagem aparece aproximada de 10% em 10% (ex.: 15%, 25%, 85%):**  
  Esse é o comportamento padrão do hardware/firmware do DualShock 4: o relatório HID envia a carga em degraus de 0 a 10 via Bluetooth.
- **O comando `controles` não é reconhecido:**  
  Feche e abra novamente o terminal após rodar `INSTALAR.bat`. Se persistir, verifique se o Python está no `PATH` executando `python --version`.

---

## 📄 Licença

Uso livre para fins pessoais e estudo. Sinta-se à vontade para adaptar e compartilhar.
