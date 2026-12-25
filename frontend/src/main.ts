import { createApp } from "vue";
import { createPinia } from "pinia";
import {
  ElAlert, ElButton, ElCheckbox, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElForm, ElFormItem, ElIcon,
  ElInput, ElOption, ElPopover, ElProgress, ElRadioButton,
  ElRadioGroup, ElSelect, ElSkeleton, ElTag, ElTooltip,
} from "element-plus";
import "element-plus/es/components/alert/style/css";
import "element-plus/es/components/button/style/css";
import "element-plus/es/components/checkbox/style/css";
import "element-plus/es/components/dropdown/style/css";
import "element-plus/es/components/dropdown-item/style/css";
import "element-plus/es/components/dropdown-menu/style/css";
import "element-plus/es/components/empty/style/css";
import "element-plus/es/components/form/style/css";
import "element-plus/es/components/form-item/style/css";
import "element-plus/es/components/icon/style/css";
import "element-plus/es/components/input/style/css";
import "element-plus/es/components/option/style/css";
import "element-plus/es/components/popover/style/css";
import "element-plus/es/components/progress/style/css";
import "element-plus/es/components/radio-button/style/css";
import "element-plus/es/components/radio-group/style/css";
import "element-plus/es/components/select/style/css";
import "element-plus/es/components/skeleton/style/css";
import "element-plus/es/components/tag/style/css";
import "element-plus/es/components/tooltip/style/css";
import "element-plus/es/components/message/style/css";
import "element-plus/es/components/message-box/style/css";
import "element-plus/es/components/option-group/style/css";
import App from "./App.vue";
import { router } from "./router";
import "./style.css";
import { installAuthSessionBoundary } from "./api/authToken";

const app = createApp(App).use(createPinia()).use(router);
for (const [name, component] of Object.entries({
  ElAlert, ElButton, ElCheckbox, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElForm, ElFormItem, ElIcon,
  ElInput, ElOption, ElPopover, ElProgress, ElRadioButton,
  ElRadioGroup, ElSelect, ElSkeleton, ElTag, ElTooltip,
})) app.component(name, component);
installAuthSessionBoundary((path) => {
  app.unmount();
  document.getElementById("app")?.replaceChildren();
  window.stop();
  window.location.replace(path);
});
app.mount("#app");
